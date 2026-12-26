"""Base Task class for pipeline data processing components.

This module defines the Task base class that all pipeline processing
components inherit from. Tasks run as independent processes and communicate
via ZeroMQ messages, enabling distributed and parallel data processing.

Key Features
------------
- Multiprocessing with ZeroMQ communication
- Automatic task registration system
- State machine with error handling
- Memory and performance monitoring
- Extensible callback system

Task Lifecycle
--------------
1. Registration (automatic via __init_subclass__)
2. Instantiation by Pipeline
3. Process startup and ZeroMQ connection
4. Message handling loop
5. Graceful shutdown
"""

# Python 3.15+ imports these when they are first used (PEP 810); older
# versions ignore __lazy_modules__. A task that never handles a table
# does not need pyarrow.
__lazy_modules__ = ["pyarrow"]

import io
import os
import abc
import sys
import time
import typing
import pickle
import traceback
import contextlib
import collections
import multiprocessing

import zmq
import numpy as np
import psutil
import pyarrow as pa
from setproctitle import setproctitle

from .error import Error
from .status import Status
from .message import Message


SECONDS_WAIT = 0.1
# how long a running task with an empty queue waits for the next message
MS_IDLE_POLL = 10
# how long sends to the next task may block while quitting
MS_SEND_TIMEOUT_QUIT = 2000
# how long sockets try to deliver outgoing messages when they are closed
MS_LINGER = 1000
# how long a quitting task keeps processing data from the previous task
SECONDS_DRAIN_ON_QUIT = 20


def has_data(data: typing.Any) -> bool:
    """Decide whether ``data`` should be processed or sent to the next task.

    ``None`` and empty containers (list, tuple, dict, str, an empty numpy
    array, ...) mean "nothing to send". Everything else is data, including
    non-empty numpy arrays and falsy values such as ``0`` or ``False``.
    """
    if data is None:
        return False
    if isinstance(data, np.ndarray):
        return data.size > 0
    try:
        return len(data) > 0
    except TypeError:
        return True


def compact_table(table: pa.Table) -> pa.Table:
    """Return ``table`` with buffers that hold only its own rows.

    A slice of a table shares the buffers of the table it was cut from,
    and pickle sends those buffers whole: a 50 000 row slice of a
    1 M row table costs as much to send as the whole table. Tables whose
    buffers are more than twice the size of their rows are copied;
    others are returned as they are.
    """
    if table.get_total_buffer_size() <= 2 * table.nbytes:
        return table
    return pa.Table.from_arrays(
        [pa.concat_arrays(column.chunks) for column in table.columns],
        schema=table.schema,
    )


class Task(multiprocessing.Process):
    """Base class for pipeline processing tasks.

    Task represents a single processing unit in the data analysis pipeline.
    Each task runs as an independent process and communicates via ZeroMQ
    messages. Tasks implement specific data processing algorithms and can
    be chained together to create complex workflows.

    Architecture
    ------------
    Tasks follow a message-driven architecture with four method categories:
    - **Handlers**: Process incoming messages from other tasks/pipeline
    - **Senders**: Dispatch outgoing messages and data
    - **Actions**: User interface methods for external control
    - **Callbacks**: Extension points for subclass customization

    Task States
    -----------
    - ⏸️ WAITING: Task idle, ready to process
    - ▶️ RUNNING: Task actively processing data
    - 🏁 FINISHED: Task completed successfully
    - ⏏️ DYING: Task shutting down
    - 🆘 PANICKING: Task in error state

    Message Protocol
    ----------------
    - ℹ️ CONFIGURE: Update user parameters
    - 🔁 CONNECT: Update system parameters
    - ▶️ START: Begin processing
    - ⏹️ STOP: Pause processing
    - ⏏️ QUIT: Shutdown task
    - 📶 DATA: Inter-task data flow
    - 🆗 REPORT: Status/monitoring info
    - 🔣 PRINT: Debug output
    - 🆘 ERROR: Error conditions

    Examples
    --------
    >>> class MyTask(Task):
    ...     def callback_process(self, data):
    ...         return process_data(data)
    >>> task = MyTask()
    >>> task.start()
    """

    # Number of messages that may wait on each link of a chain that starts
    # with this task (ZMQ high-water mark). A sender blocks when the next
    # task falls behind, so an offline source like LoadFiles cannot fill
    # the memory with the whole run. None keeps ZMQ's default (1000).
    HIGH_WATER_MARK: int | None = None

    # Dunders

    class_registry = {}

    def __init_subclass__(cls, **kwargs):
        """Register Task subclasses in global registry.

        Automatically registers each Task subclass by name, enabling
        dynamic task creation by the Pipeline class.

        Parameters
        ----------
        **kwargs
            Additional subclass initialization parameters.

        Notes
        -----
        Task registration is automatic - no manual registration required.
        """

        super().__init_subclass__(**kwargs)
        Task.class_registry[cls.__name__] = cls

    def __init__(self, **kwargs):
        """Initialize a new Task instance.

        Sets up the task's multiprocessing environment, ZeroMQ messaging,
        and internal state management structures.

        Parameters
        ----------
        **kwargs
            Task-specific configuration parameters passed from Pipeline.

        Notes
        -----
        Typically called automatically by Pipeline.create_task() rather
        than directly by user code.
        """

        super().__init__()

        self.kwargs = kwargs
        self.name = self.__class__.__name__
        self.config = {}
        self.status = None
        self._queue = collections.deque()
        self._context = None
        self._socket_push = None
        self._socket_pull = None
        self._socket_dealer = None
        self._address_push = None
        self._address_pull = None
        self._address_dealer = None
        self._poller = None
        self._is_start = False
        self._is_final = False
        self._quit_requested = False
        # set by the pipeline (from the first task of the chain) before the
        # process starts; it must be set before the sockets connect
        self._high_water_mark = None

        # get's set in pipeline before starting the task
        self.address_router = None

        self._heart_beat_timestamp = 0
        self._ps_data = None
        self._pending_report = {}
        self._last_report_flush_time = 0

    def do_init(self) -> None:
        """
        ``init`` callback, called once when the task process starts.

        Set all defaults here: ``do_configure`` is only called with a
        non-empty configuration, so a task cannot rely on it for defaults.
        """

        pass

    def do_start(self) -> None:
        """
        ``start`` callback.
        """

        pass

    def do_stop(self) -> None:
        """
        ``stop`` callback.
        """

        pass

    def do_quit(self) -> None:
        """
        ``quit`` callback.
        """

        pass

    def do_connect(self, address_pull: str, is_start: bool, is_final: bool) -> None:
        """
        ``connect`` callback.

        Parameters:
            address_pull: ZMQ pll address.
            is_start: First task flag.
            is_final: Last task flag.
        """

        pass

    def do_configure(self, config: dict) -> None:
        """
        ``configure`` callback.

        Only called with a non-empty ``config``; set defaults in ``do_init``.

        Parameters:
            config: Configuration for configuring.
        """

        pass

    def do_wait(self) -> None:
        """
        ``wait`` callback.
        """

        pass

    def do_work(self, datum: typing.Any) -> None:
        """
        ``work`` callback.

        Parameters:
            datum: Data for working.
        """

        pass

    # Handlers

    def _handle_start(self) -> None:
        """
        Handles ``Message.START``.
        """

        self.begin()

    def _handle_stop(self) -> None:
        """
        Handles ``Message.STOP``.
        """

        while self._queue:
            self.poll()
            self.work()

        self.stop()

    def _handle_quit(self) -> None:
        """
        Handles ``Message.QUIT``.

        Only requests the quit: ``run`` then calls ``quit``, which still needs
        to know whether the task was running.
        """

        self._quit_requested = True

    def _handle_connect(
        self, address_pull: str, is_start: bool, is_final: bool
    ) -> None:
        """
        Handles ``Message.CONNECT``.

        Parameters:
            address_pull: ZMQ pll address.
            is_start: First task flag.
            is_final: Last task flag.
        """

        self.connect(address_pull, is_start, is_final)

    def _handle_configure(self, config: dict) -> None:
        """
        Handles ``Message.CONFIGURE``.

        Parameters:
            config: Configuration recieved.
        """

        self.configure(config)

    def _handle_data(self, data: typing.Any) -> None:
        """
        Handles ``Message.DATA``.

        Parameters:
            data: Data recieved.
        """

        self._queue.append(data)
        self.report({"queue": len(self._queue)})

    def _handle_finished(self):
        # finish work
        while self._queue:
            self.poll()
            self.work()

        # handle left over and open files, etc.
        self._call_hook(self.do_stop)

        # always pass FINISHED on, so that the rest of the chain finishes
        self.send_finished()
        self.report({"status": self.status})

    # Senders

    def _send_stop(self) -> None:
        """
        Sends ``Message.STOP``.
        """

        if not self._is_final:
            self._push(Message.STOP)

    def send_finished(self) -> None:
        """
        Sends ``Message.FINISHED``.

        The task is FINISHED afterwards, also if it failed (PANICKING)
        earlier: the error has been reported already, and the pipeline
        has to be able to finish the run (applications wait for FINISHED).
        """
        self.status = Status.FINISHED

        if not self._is_final:
            self._push(Message.FINISHED)
        else:
            self.send_report({"task finished": True})

        self.flush_report()

    def send_data(self, data: typing.Any) -> None:
        """
        Sends ``Message.DATA``.

        ``None`` and empty containers are not sent (see ``has_data``).
        A slice of a larger ``pyarrow.Table`` is sent as a compact copy
        (see ``compact_table``).

        Parameters:
            data: Data to send.
        """

        if has_data(data) and not self._is_final:
            # data can only be a table if pyarrow is loaded; checking
            # sys.modules keeps a lazy pyarrow from being imported here
            if "pyarrow" in sys.modules and isinstance(data, pa.Table):
                data = compact_table(data)
            self._push(Message.DATA(data))

    def _push(self, msg: typing.Any) -> None:
        """Send a message to the next task.

        If the next task is busy (its queue is full), the pending report
        is flushed before waiting, so the pipeline sees how far this task
        got. While quitting, the next task may already be gone; the send
        then times out and the message is dropped instead of blocking
        forever.
        """
        frame = pickle.dumps(msg, protocol=pickle.HIGHEST_PROTOCOL)
        try:
            self._socket_push.send(frame, flags=zmq.NOBLOCK)
            return
        except zmq.Again:
            self.flush_report()
        try:
            self._socket_push.send(frame)
        except zmq.Again:
            print(
                f"{self.name}: next task did not accept {msg!r:.40}, dropped it",
                file=sys.stderr,
            )

    def _call_hook(self, hook, *args) -> bool:
        """Call a ``do_*`` hook and report its output.

        Returns:
            True if the hook succeeded, False if it raised (the task is
            then PANICKING and the error has been sent to the pipeline).
        """
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out):
                hook(*args)
        except Exception:
            self.print(out.getvalue())
            self.panic(Error(traceback.format_exc()))
            return False
        self.print(out.getvalue())
        return True

    def flush_report(self) -> None:
        """Flushes any pending reports to the pipeline."""
        if self._pending_report and self._socket_dealer:
            msg = pickle.dumps(
                Message.REPORT(self._pending_report), protocol=pickle.HIGHEST_PROTOCOL
            )
            self._socket_dealer.send(msg)
            self._pending_report = {}
            self._last_report_flush_time = time.time()

    def send_report(self, report: dict, force: bool = False) -> None:
        """
        Sends ``Message.REPORT``.

        Parameters:
            report: Report to send.
            force: Force immediate dispatch bypassing rate limiter.
        """
        if not report:
            return

        self._pending_report.update(report)

        # Critical lifecycle keys must be dispatched immediately
        critical_keys = {
            "status",
            "task finished",
            "address_push",
            "address_pull",
            "is_start",
            "is_final",
            "meta-start-time",
            "meta-end-time",
        }

        if force or any(k in report for k in critical_keys):
            self.flush_report()
            return

        now = time.time()
        if now - self._last_report_flush_time >= 0.5:
            self.flush_report()

    def _send_print(self, string: str) -> None:
        """
        Sends ``Message.PRINT``.

        Parameters:
            string: String to send.
        """

        if string:
            msg = pickle.dumps(Message.PRINT(string), protocol=pickle.HIGHEST_PROTOCOL)
            self._socket_dealer.send(msg)

    def _send_error(self, error: Error) -> None:
        """
        Sends ``Message.ERROR``.

        Parameters:
            error: Error to send.
        """

        if error:
            msg = pickle.dumps(Message.ERROR(error), protocol=pickle.HIGHEST_PROTOCOL)
            self._socket_dealer.send(msg)

    # Actions

    def init(self):
        if self.address_router is None:
            print(f"ERROR  no router address given in {self.name}!")

        self.status = Status.WAITING
        self._context = zmq.Context()
        self._socket_dealer = self._context.socket(zmq.DEALER)
        self._socket_push = self._context.socket(zmq.PUSH)
        self._socket_pull = self._context.socket(zmq.PULL)
        if self._high_water_mark is not None:
            self._socket_push.setsockopt(zmq.SNDHWM, self._high_water_mark)
            self._socket_pull.setsockopt(zmq.RCVHWM, self._high_water_mark)
        self._socket_dealer.setsockopt(zmq.IDENTITY, self.name.encode())
        self._socket_dealer.connect(self.address_router)
        self._address_push = self._socket_push.bind_to_random_port("tcp://127.0.0.1")
        self._address_push = f"tcp://127.0.0.1:{self._address_push}"
        self._poller = zmq.Poller()
        self._poller.register(self._socket_dealer, zmq.POLLIN)
        self._poller.register(self._socket_pull, zmq.POLLIN)

        # a failing do_init leaves the task PANICKING
        self._call_hook(self.do_init)

        self.report({"status": self.status, "address_push": self._address_push})

    def begin(self):
        """
        Starts the task. If ``do_start`` fails, the task stays PANICKING
        and does not work; starting again can recover it.
        """

        if self._call_hook(self.do_start):
            self.status = Status.RUNNING
            self.report({"status": self.status})

    def stop(self):
        """
        Stops the task and passes STOP on to the next task. If ``do_stop``
        fails, the task stays PANICKING, but STOP is still passed on.
        """

        if self._call_hook(self.do_stop):
            self.status = Status.WAITING
            self.report({"status": self.status})
        self._send_stop()

    def quit(self):
        """
        Quits the task: stops it if it is running or failed (``do_stop`` is
        not called again for a task that already finished or stopped), calls
        ``do_quit`` and closes the sockets.

        A task that is not the first one first processes the data that the
        previous task sent before it quit, until its STOP or FINISHED
        arrives (the pipeline quits the tasks in chain order).
        """

        # the next task may already be gone, so don't block on sends
        if self._socket_push:
            self._socket_push.setsockopt(zmq.SNDTIMEO, MS_SEND_TIMEOUT_QUIT)

        active = (Status.RUNNING, Status.PANICKING)
        if self.status in active and not self._is_start and self._address_pull:
            deadline = time.time() + SECONDS_DRAIN_ON_QUIT
            while self.status in active and time.time() < deadline:
                self.poll()
                if self._queue:
                    self.work()
                else:
                    self._poller.poll(MS_IDLE_POLL)

        if self.status in active:
            self.stop()

        self._call_hook(self.do_quit)

        self.status = Status.DYING
        self.report({"status": self.status})

        # Flush any remaining metadata/metrics before pulling the plug
        self.flush_report()

        # give outgoing messages (final data, reports) a moment to be delivered
        if self._socket_pull:
            self._socket_pull.setsockopt(zmq.LINGER, 0)
            self._socket_pull.close()
        if self._socket_push:
            self._socket_push.setsockopt(zmq.LINGER, MS_LINGER)
            self._socket_push.close()
        if self._socket_dealer:
            self._socket_dealer.setsockopt(zmq.LINGER, MS_LINGER)
            self._socket_dealer.close()
        if self._context:
            self._context.term()

    def connect(self, address_pull: str, is_start: bool, is_final: bool):
        """
        Connects the task.

        Parameters:
            address_pull: ZMQ pll address.
            is_start: First task flag.
            is_final: Last task flag.
        """

        try:
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.do_connect(address_pull, is_start, is_final)
                self.print(out.getvalue())
        except Exception as err:
            self.panic(Error(traceback.format_exc()))

        if address_pull:
            self._socket_pull.connect(address_pull)
        elif self._address_pull:
            self._socket_pull.disconnect(self._address_pull)

        self._address_pull = address_pull
        self._is_start = is_start
        self._is_final = is_final
        self.send_report(
            {
                "address_pull": self._address_pull,
                "address_push": self._address_push,
                "is_start": self._is_start,
                "is_final": self._is_final,
            }
        )

    def configure(self, config: dict):
        """
        Configures the task.

        Parameters:
            config: Configuration for configuring.
        """

        if not config:
            return

        try:
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.do_configure(config)
                self.print(out.getvalue())
        except Exception as err:
            self.panic(Error(traceback.format_exc()))

        self.config |= config

    def panic(self, error: Error):
        """
        Panics for the task.

        Parameters:
            error: Error for panicking.
        """

        self.status = Status.PANICKING
        self._send_error(error)
        self.report({"status": self.status})

    def wait(self):
        """
        Waits for the task.
        """

        try:
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.do_wait()
                self.print(out.getvalue())
        except Exception as err:
            self.panic(Error(traceback.format_exc()))

        # wait for the next message, but not longer than SECONDS_WAIT:
        # control messages (connect, configure, quit) are handled at once
        self._poller.poll(1000 * SECONDS_WAIT)

    def work(self) -> None:
        """
        Works for the task.
        """

        val = self._queue.popleft() if self._queue else None

        # the first task produces data, so do_work is called without input
        if self._is_start or has_data(val):
            if val is Message.FINISHED:
                self.send_finished()
                return

            try:
                # with contextlib.redirect_stdout(io.StringIO()) as out:
                #     ret = self.do_work(val)
                #     self._send_data(ret)
                # self.print(out.getvalue())
                ret = self.do_work(val)
                if ret is not None:
                    self.send_data(ret)
            except Exception as err:
                self.panic(Error(traceback.format_exc()))

    def report(self, report: dict) -> None:
        """
        Reports for the task.

        Parameters:
            report: Report to report.
        """

        self.send_report(report)

    def print(self, string: str) -> None:
        """
        Prints for the task.

        Parameters:
            string: String to print.
        """

        self._send_print(string)

    def send(self, report: typing.Any) -> None:
        """
        Reports for the task.

        Parameters:
            data: Data to send.
        """

        self.send_data(report)

    def poll(self):
        """
        Listens to sockets for the task.
        """

        # from pipeline
        try:
            msg = self._socket_dealer.recv(flags=zmq.NOBLOCK)
            msg = pickle.loads(msg)

            if type(msg) == Message.CONNECT:
                self._handle_connect(*msg())
            elif type(msg) == Message.CONFIGURE:
                self._handle_configure(*msg())
            elif msg == Message.START:
                self._handle_start()
            elif msg == Message.STOP:
                self._handle_stop()
            elif msg == Message.QUIT:
                self._handle_quit()
            else:  # pragma: no cover
                print(f"Error to unhandled message 1 {msg}")
                assert False
        except zmq.Again:
            pass

        # from previous task
        try:
            msg = self._socket_pull.recv_pyobj(flags=zmq.NOBLOCK)

            if type(msg) == Message.DATA:
                self._handle_data(*msg())
            elif msg == Message.STOP:
                self._handle_stop()
            elif msg == Message.FINISHED:
                self._handle_finished()
            else:  # pragma: no cover
                print(f"Error to unhandled message 2 {msg}")
                assert False
        except zmq.Again:
            pass

    def send_heart_beat(self):
        "send a heart beat every second"
        now = time.time()
        if now - self._heart_beat_timestamp > 0.5:  # TODO: slow down later
            parent = multiprocessing.parent_process()
            if parent is not None and not parent.is_alive():
                print(
                    f"Task {self.name} shutting down: parent process died.",
                    file=sys.stderr,
                )
                sys.exit(0)

            if self._ps_data is None:
                self._ps_data = psutil.Process(self.pid)

            self.send_report(
                {
                    "name": self.name,
                    "status": self.status,
                    "cpu": self._ps_data.cpu_percent(),
                    "memory": self._ps_data.memory_info().rss,
                    "queue": len(self._queue),
                    "activity": now,
                }
            )

            self._heart_beat_timestamp = now

    def run(self):
        """
        Represents the task.
        """

        # for tools that list processes, e.g. ps
        setproctitle(f"pixie16-{self.name}")

        self.init()

        while True:
            self.poll()

            self.send_heart_beat()

            if self._quit_requested or self.status == Status.DYING:
                self.quit()
                break

            if self.status == Status.RUNNING:
                if self._is_start or self._queue:
                    self.work()
                else:
                    # nothing to do: wait for the next message (data or
                    # control) instead of spinning at 100% CPU
                    self._poller.poll(MS_IDLE_POLL)
            elif self.status == Status.WAITING:
                self.wait()
            elif self.status == Status.FINISHED:
                self.wait()
            elif self.status == Status.PANICKING:
                self.wait()
            else:
                print(f"Error unhandled run status {self.status}")

                assert False
