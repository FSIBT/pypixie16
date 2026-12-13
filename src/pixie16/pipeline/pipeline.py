"""Pipeline orchestration for multi-process data analysis workflows.

This module implements the main Pipeline class that coordinates distributed
data processing tasks using ZeroMQ for inter-process communication. The
pipeline provides real-time monitoring, error handling, and dynamic task
management for complex analysis workflows.

Key Components
--------------
- Pipeline: Main orchestrator class
- ZeroMQ-based message routing
- Dynamic task creation and management
- Real-time status monitoring
- Error propagation and handling
"""

import sys
import copy
import time
import typing
import pickle
import itertools

import zmq

from .task import Task
from .error import Error
from .status import Status
from .message import Message

from rich import print


class Pipeline:
    """Main orchestrator for multi-process data analysis workflows.

    The Pipeline class manages a collection of Task processes connected via
    ZeroMQ messaging. It provides a framework for building complex data
    processing workflows with real-time monitoring and control.

    The pipeline operates as a state machine with four main states:
    - ⏸️ WAITING: Pipeline idle, ready to accept tasks
    - ▶️ RUNNING: Pipeline actively processing data
    - ⏏️ DYING: Pipeline shutting down gracefully
    - 🆘 PANICKING: Pipeline in error state

    Message Types
    -------------
    - ℹ️ CONFIGURE: Update user-configurable parameters
    - 🔁 CONNECT: Update system/network parameters
    - ▶️ START: Begin data processing
    - ⏹️ STOP: Pause processing, return to waiting
    - ⏏️ QUIT: Shutdown pipeline and all tasks
    - 📶 DATA: Inter-task data transmission
    - 🆗 REPORT: Status and monitoring information
    - 🔣 PRINT: Debug/logging output
    - 🆘 ERROR: Error conditions and exceptions

    Examples
    --------
    >>> pipeline = Pipeline()
    >>> pipeline.create_task("GatherData")
    >>> pipeline.create_task("ConvertToEvents")
    >>> pipeline.start()
    """

    # Dunders

    def __init__(self, task_kwargs=None):
        self.status = Status.WAITING
        self.tasks_active = []
        self.tasks_all = {}
        self.reports = {}
        self.task_kwargs = task_kwargs or {}
        self.context = zmq.Context()
        self.socket_router = self.context.socket(zmq.ROUTER)
        port = self.socket_router.bind_to_random_port("tcp://127.0.0.1")
        self.address_router = f"tcp://127.0.0.1:{port}"
        self._closed = False
        self._high_water_mark = None

    def create_task(self, name: str):
        """Create and register a new task process.

        Instantiates a task class by name from the global task registry,
        configures it with pipeline parameters, and starts the process.

        Parameters
        ----------
        name : str
            Task class name as registered in Task.class_registry.

        Raises
        ------
        ValueError
            If task name not found in Task.class_registry.

        Notes
        -----
        Tasks are automatically connected to the pipeline's ZeroMQ router
        and inherit any task_kwargs passed to the pipeline constructor.
        """

        if name in self.tasks_all:
            return

        if name not in Task.class_registry:
            raise ValueError(f"PANICKING cannot find task '{name}'")

        task = Task.class_registry[name](**self.task_kwargs)
        # messages that may wait on the task's links (see
        # Task.HIGH_WATER_MARK), decided in connect()
        task._high_water_mark = self._high_water_mark
        self.tasks_all[name] = task
        task.address_router = self.address_router
        task.daemon = True
        task.start()

    def handle_report(self, name: str, report: dict[str, typing.Any]) -> None:
        """
        Handles ``Message.REPORT``.

        Parameters:
            name: Task name.
            report: Recieved report.
        """

        if name not in self.tasks_all:
            print("ERROR: pipeline got a message from a non-active task")

        if name in self.reports:
            self.reports[name] |= report
        else:
            self.reports[name] = report

        # reports of different tasks arrive in any order: a task that
        # failed before the run finished may report it after the last
        # task reported FINISHED, which must not undo FINISHED
        if (
            "status" in report
            and report["status"] == Status.PANICKING
            and self.status != Status.FINISHED
        ):
            self.status = Status.PANICKING

        if (
            "task finished" in report
            and self.tasks_active
            and name == self.tasks_active[-1]
        ):
            self.status = Status.FINISHED

    def handle_print(self, name: str, string: str) -> None:
        """
        Handles ``Message.PRINT``.

        Parameters:
            name: Task name.
            string: Recieved string.
        """

        assert name in self.tasks_all
        print(string, end="")

    def handle_error(self, name: str, err: Error) -> None:
        """
        Handles ``Message.ERROR``.

        Parameters:
            name: Task name.
            err: Recieved error.
        """

        assert name in self.tasks_all

        # see handle_report: an error that arrives after FINISHED happened
        # before the run finished
        if self.status != Status.FINISHED:
            self.status = Status.PANICKING
        print(err)

    def update_active_tasks_status(self, msg_type: Message):
        for name in self.tasks_active:
            msg = pickle.dumps(msg_type)
            self.socket_router.send_multipart([name.encode(), msg])

    def send_connect(
        self, name: str, address_pull: str, is_start: bool, is_final: bool
    ) -> None:
        """
        Sends ``Message.CONNECT``.

        Parameters:
            name: Task name.
            address_pull: ZMQ pull socket address.
            is_start: First task flag.
            is_final: Last task flag.
        """

        if name not in self.tasks_all:
            raise ValueError

        msg = pickle.dumps(Message.CONNECT(address_pull, is_start, is_final))
        self.socket_router.send_multipart([name.encode(), msg])

    # Actions

    def connect(self, tasks_active: list[str]) -> None:
        """
        Does connecting.

        Parameters:
            tasks_active: Names of tasks to connect.

        Raises:
            RuntimeError: Not all tasks responding.
        """

        # Clearing messages and updating status.
        self.status = Status.WAITING
        self.reports = {}

        now = time.time()

        # Pausing & disconnecting old tasks.
        # The ROUTER drops messages to tasks that have not connected yet, so
        # this first CONNECT (which only resets the connections) can be lost
        # for new tasks. That is fine: we wait for every task to report
        # below, and only then send the CONNECT with the real addresses.
        # bound the queues of a chain whose first task asks for it (offline
        # sources); this applies to tasks created now, reused tasks keep
        # their sockets
        first = Task.class_registry.get(tasks_active[0]) if tasks_active else None
        self._high_water_mark = first.HIGH_WATER_MARK if first else None
        for name in [*self.tasks_all, *tasks_active]:
            self.create_task(name)
            self.send_connect(name, None, False, False)

        # Waiting for reinitialization reports.
        self.tasks_active = tasks_active
        while not set(self.tasks_active).issubset(set(self.reports.keys())):
            self.poll()
            if time.time() - now > 30:
                raise RuntimeError(
                    f"ERROR: Not all tasks responding: got {self.reports.keys()}, expected {self.tasks_active}"
                )

        # tasks that are no longer part of the chain may still send reports
        # from the disconnect: collect them for a moment, then delete them
        old_tasks = [t for t in self.tasks_all if t not in self.tasks_active]
        if old_tasks:
            for i in range(10 * len(self.tasks_active)):
                self.poll()
                time.sleep(0.01)
        for t in old_tasks:
            if t in self.reports:
                del self.reports[t]

        # Connecting new tasks
        prev = None
        for name in tasks_active:
            self.send_connect(
                name,
                self.reports[prev]["address_push"] if prev else None,
                self.tasks_active[0] == name,
                self.tasks_active[-1] == name,
            )
            prev = name

        self.configure({})

    def start(self) -> None:
        self.status = Status.RUNNING
        self.update_active_tasks_status(Message.START)

    def stop(self) -> None:
        """Stop the pipeline.

        STOP is sent to the first task only. Each task finishes its queue,
        calls ``do_stop`` once and passes STOP on to the next task, so that
        data sent by ``do_stop`` still reaches the tasks further down.
        """
        self.status = Status.WAITING
        if not self.tasks_active:
            return
        msg = pickle.dumps(Message.STOP)
        self.socket_router.send_multipart([self.tasks_active[0].encode(), msg])

    def quit(self, timeout: float = 30) -> None:
        """Quit all tasks and close the pipeline.

        The tasks of the chain quit one after the other, starting with the
        first one: a task that is still running calls ``do_stop`` when it
        quits, and the data and FINISHED message it sends then still reach
        the tasks further down, which are still running. Tasks that are not
        part of the chain quit afterwards.

        Parameters:
            timeout: Seconds to wait for each task to exit before it is
                terminated (a quitting task processes the remaining data
                from the previous task for up to 20 s).
        """
        if self._closed:
            return
        self.status = Status.DYING
        order = [name for name in self.tasks_active if name in self.tasks_all]
        order += [name for name in self.tasks_all if name not in order]
        for name in order:
            task = self.tasks_all[name]
            msg = pickle.dumps(Message.QUIT)
            self.socket_router.send_multipart([name.encode(), msg])
            deadline = time.time() + timeout
            while task.is_alive() and time.time() < deadline:
                # keep receiving reports, prints and errors while waiting
                if not self.poll():
                    task.join(0.01)
            if task.is_alive():
                print(f"[red]ERROR[/] task {name} did not quit, terminating it")
                task.terminate()
                task.join(1)
        while self.poll():
            pass
        self.close()

    def close(self) -> None:
        """Close the pipeline's socket and ZeroMQ context."""
        if self._closed:
            return
        self._closed = True
        self.socket_router.close(linger=0)
        self.context.term()

    def send_kill(self, name: str):
        """
        Kills the given task.

        Parameters:
            name: Task to kill.
        """

        self.tasks_all[name].kill()
        self.tasks_all[name].join()

    def kill(self) -> None:
        """
        Kills all tasks.
        """
        self.status = None
        for name in self.tasks_all:
            self.send_kill(name)
        self.close()

    def configure(self, config: dict[str, typing.Any]) -> None:
        """
        Configures all task by sending the `config` dictionary to all tasks

        Parameters:
            config: Parameters to send.
        """

        self.update_active_tasks_status(Message.CONFIGURE(config))

    def poll(self) -> bool:
        """
        Does listening. Returns True if a message was received, False otherwise
        (also after the pipeline was closed by ``quit``).
        """
        if self._closed:
            return False

        try:
            name, msg = self.socket_router.recv_multipart(flags=zmq.NOBLOCK)
        except zmq.Again:
            return False

        name = name.decode()
        msg = pickle.loads(msg)

        if type(msg) == Message.REPORT:
            self.handle_report(name, *msg())
        elif type(msg) == Message.ERROR:
            self.handle_error(name, *msg())
        elif type(msg) == Message.PRINT:
            self.handle_print(name, *msg())
        else:  # pragma: no cover
            assert False

        return True
