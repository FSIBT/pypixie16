"""End-to-end tests of the pipeline with real processes and ZeroMQ sockets.

The test tasks are defined at module level, so that they can be imported
in the task processes (which are started with "spawn" or "forkserver" on
some platforms).
"""

import sys
import time

import numpy as np
import psutil
import pytest
from setproctitle import getproctitle

from pixie16.pipeline import Pipeline, Status, Task
from pixie16.pipeline.task import has_data

# items the source sends; None and empty containers are not forwarded
ITEMS = [
    np.arange(5, dtype=np.uint32),
    [],
    0,
    {"module": 2},
    np.array([], dtype=np.uint32),
    None,
    "text",
    False,
]
EXPECTED = [("ndarray", [0, 1, 2, 3, 4]), 0, {"module": 2}, "text", False]


def summarize(value):
    if isinstance(value, np.ndarray):
        return ("ndarray", value.tolist())
    return value


class E2ECounting(Task):
    """Reports how often do_stop and do_quit were called, and when."""

    def do_init(self):
        self.stops = 0
        self.quits = 0

    def do_stop(self):
        self.stops += 1
        self.report({"stops": self.stops, "stop_time": time.time()})

    def do_quit(self):
        self.quits += 1
        self.report({"quits": self.quits})


class E2ESource(E2ECounting):
    """Sends ITEMS and then FINISHED."""

    def do_start(self):
        self.index = 0

    def do_work(self, value):
        if self.index < len(ITEMS):
            self.index += 1
            return ITEMS[self.index - 1]
        if self.index == len(ITEMS):
            self.index += 1
            self.send_finished()
        time.sleep(0.01)


class E2EIdleSource(E2ECounting):
    """Sends nothing while running, and one last item from do_stop."""

    def do_work(self, value):
        time.sleep(0.01)

    def do_stop(self):
        super().do_stop()
        self.send_data("final")


class E2EMiddle(E2ECounting):
    def do_work(self, value):
        return value


class E2ESink(E2ECounting):
    def do_init(self):
        super().do_init()
        self.received = []

    def do_work(self, value):
        self.received.append(summarize(value))
        self.report({"received": list(self.received)})


class E2EEventSink(Task):
    """Collects statistics about the events it receives."""

    def do_init(self):
        self.count = 0
        self.channels = set()
        self.slots = set()
        self.sorted = True  # each table is sorted by chunk_timestamp

    def do_work(self, events):
        self.count += len(events)
        self.channels |= set(events["channel"].to_pylist())
        self.slots |= set(events["slot"].to_pylist())
        if "chunk_timestamp" in events.column_names:
            times = events["chunk_timestamp"].to_numpy()
            self.sorted &= bool((times[1:] >= times[:-1]).all())
        self.report(
            {
                "events": self.count,
                "channels": sorted(self.channels),
                "slots": sorted(self.slots),
                "sorted": self.sorted,
            }
        )


class E2EStallingSink(Task):
    """Counts the rows it receives, after a long stall on the first table."""

    def do_init(self):
        self.tables = 0
        self.rows = 0

    def do_work(self, table):
        if self.tables == 0:
            self.report({"stalled": True})
            self.flush_report()
            time.sleep(STALL)
        self.tables += 1
        self.rows += len(table)
        self.report({"tables": self.tables, "rows": self.rows})


STALL = 3


class E2EFailOnce(E2ECounting):
    """Passes data on, but fails on the first item."""

    def do_init(self):
        super().do_init()
        self.calls = 0

    def do_work(self, value):
        self.calls += 1
        if self.calls == 1:
            raise RuntimeError("failing once on purpose")
        return value


BURST = 300


class E2EBurstSource(E2ECounting):
    """Sends BURST items as fast as possible, then idles."""

    def do_start(self):
        self.sent = 0

    def do_work(self, value):
        if self.sent < BURST:
            self.sent += 1
            if self.sent == BURST:
                self.report({"sent": self.sent})
            return [self.sent]
        time.sleep(0.01)


class E2ESlowMiddle(E2ECounting):
    def do_work(self, value):
        time.sleep(0.005)
        return value


class E2ECountingSink(E2ECounting):
    def do_init(self):
        super().do_init()
        self.count = 0

    def do_work(self, value):
        self.count += 1
        self.report({"count": self.count})


class E2EBootFails(Task):
    """A task that boots the modules in do_init, and booting fails."""

    def do_init(self):
        from pixie16.C_library_sdk import BootError

        raise BootError("boot_module: cannot open firmware file /no/such/file")


class E2EFailingStart(Task):
    def do_start(self):
        raise RuntimeError("do_start failed on purpose")

    def do_stop(self):
        self.report({"stopped": True})

    def do_work(self, value):
        self.report({"worked": True})
        time.sleep(0.01)


def wait_until(pipeline, predicate, timeout=20):
    deadline = time.time() + timeout
    while time.time() < deadline:
        while pipeline.poll():
            pass
        if predicate():
            return True
        time.sleep(0.01)
    return predicate()


def report(pipeline, task, key, default=None):
    return pipeline.reports.get(task, {}).get(key, default)


@pytest.fixture
def pipeline():
    pipe = Pipeline()
    yield pipe
    pipe.quit(timeout=10)


@pytest.mark.parametrize(
    "data, expected",
    [
        (None, False),
        ([], False),
        ({}, False),
        ((), False),
        ("", False),
        (np.array([]), False),
        (np.zeros((0, 3)), False),
        (np.arange(3), True),
        (np.array(0), True),
        ([np.array([], dtype=np.uint32)], True),
        (0, True),
        (False, True),
        ("x", True),
        ({"a": 1}, True),
    ],
)
def test_has_data(data, expected):
    assert has_data(data) is expected


def test_data_flows_through_the_chain_and_finishes(pipeline):
    pipeline.connect(["E2ESource", "E2EMiddle", "E2ESink"])
    pipeline.start()

    assert wait_until(pipeline, lambda: pipeline.status == Status.FINISHED)
    assert wait_until(
        pipeline, lambda: report(pipeline, "E2ESink", "received") == EXPECTED
    )
    # FINISHED calls do_stop once in every task after the first
    assert report(pipeline, "E2EMiddle", "stops") == 1
    assert report(pipeline, "E2ESink", "stops") == 1


def test_idle_task_does_not_spin(pipeline):
    pipeline.connect(["E2EIdleSource", "E2ESink"])
    pipeline.start()
    assert wait_until(
        pipeline, lambda: report(pipeline, "E2ESink", "status") == Status.RUNNING
    )

    sink = psutil.Process(pipeline.tasks_all["E2ESink"].pid)
    before = sum(sink.cpu_times()[:2])
    wait_until(pipeline, lambda: False, timeout=1.0)
    used = sum(sink.cpu_times()[:2]) - before

    # a busy loop would use about one second of CPU time
    assert used < 0.5


@pytest.mark.skipif(sys.platform != "linux", reason="titles differ by platform")
def test_processes_have_the_name_of_their_task(pipeline):
    title = getproctitle()
    pipeline.connect(["E2EIdleSource", "E2ESink"])
    pipeline.start()
    assert wait_until(
        pipeline, lambda: report(pipeline, "E2ESink", "status") == Status.RUNNING
    )
    for name in ("E2EIdleSource", "E2ESink"):
        process = psutil.Process(pipeline.tasks_all[name].pid)
        assert process.cmdline()[0].strip() == f"pixie16-{name}"
    assert getproctitle() == title  # only the tasks change


def test_stop_calls_do_stop_once_per_task_in_order(pipeline):
    tasks = ["E2EIdleSource", "E2EMiddle", "E2ESink"]
    pipeline.connect(tasks)
    pipeline.start()
    assert wait_until(
        pipeline,
        lambda: all(report(pipeline, t, "status") == Status.RUNNING for t in tasks),
    )

    pipeline.stop()

    assert wait_until(pipeline, lambda: report(pipeline, "E2ESink", "stops") == 1)
    wait_until(pipeline, lambda: False, timeout=0.5)  # a second STOP would show up
    assert [report(pipeline, t, "stops") for t in tasks] == [1, 1, 1]
    times = [report(pipeline, t, "stop_time") for t in tasks]
    assert times == sorted(times)
    # data sent by do_stop of the first task reaches the end of the chain
    assert report(pipeline, "E2ESink", "received") == ["final"]


def test_failing_start_stays_panicking(pipeline):
    pipeline.connect(["E2EFailingStart"])
    pipeline.start()

    assert wait_until(pipeline, lambda: pipeline.status == Status.PANICKING)
    wait_until(pipeline, lambda: False, timeout=0.5)
    assert report(pipeline, "E2EFailingStart", "status") == Status.PANICKING
    assert report(pipeline, "E2EFailingStart", "worked") is None


def test_quit_while_running_stops_and_delivers_final_data(pipeline):
    tasks = ["E2EIdleSource", "E2EMiddle", "E2ESink"]
    pipeline.connect(tasks)
    pipeline.start()
    assert wait_until(
        pipeline,
        lambda: all(report(pipeline, t, "status") == Status.RUNNING for t in tasks),
    )
    processes = [pipeline.tasks_all[t] for t in tasks]

    start = time.time()
    pipeline.quit(timeout=10)

    assert time.time() - start < 10
    assert not any(p.is_alive() for p in processes)
    assert [report(pipeline, t, "stops") for t in tasks] == [1, 1, 1]
    assert [report(pipeline, t, "quits") for t in tasks] == [1, 1, 1]
    assert report(pipeline, "E2ESink", "received") == ["final"]


def test_quit_after_finish_does_not_call_do_stop_again(pipeline):
    pipeline.connect(["E2ESource", "E2EMiddle", "E2ESink"])
    pipeline.start()
    assert wait_until(pipeline, lambda: pipeline.status == Status.FINISHED)
    assert wait_until(pipeline, lambda: report(pipeline, "E2ESink", "stops") == 1)

    pipeline.quit(timeout=10)

    assert report(pipeline, "E2EMiddle", "stops") == 1
    assert report(pipeline, "E2ESink", "stops") == 1
    assert report(pipeline, "E2ESink", "quits") == 1


def test_dummy_data_through_the_event_chain(pipeline):
    """The chain of a real data acquisition, fed by DummyData."""
    pipeline.connect(
        [
            "DummyData",
            "ConvertToEvents",
            "PickSingleModule",
            "SortEvents",
            "E2EEventSink",
        ]
    )
    pipeline.configure({"runtime": 1, "module": 0})
    pipeline.start()

    assert wait_until(pipeline, lambda: pipeline.status == Status.FINISHED)
    assert wait_until(
        pipeline, lambda: report(pipeline, "E2EEventSink", "events", 0) > 0
    )
    # the recording has events from channels 9 and 10 of the module in slot 2
    assert report(pipeline, "E2EEventSink", "events") > 1000
    assert report(pipeline, "E2EEventSink", "channels") == [9, 10]
    assert report(pipeline, "E2EEventSink", "slots") == [2]
    assert report(pipeline, "E2EEventSink", "sorted") is True


def test_a_task_failing_once_does_not_prevent_finishing(pipeline):
    """Applications wait for FINISHED, e.g. to start the next run."""
    pipeline.connect(["E2ESource", "E2EFailOnce", "E2ESink"])
    pipeline.start()

    assert wait_until(pipeline, lambda: report(pipeline, "E2EFailOnce", "stops") == 1)
    # heartbeats of the task that failed must not undo FINISHED
    wait_until(pipeline, lambda: False, timeout=1.5)
    assert pipeline.status == Status.FINISHED
    assert report(pipeline, "E2EFailOnce", "status") == Status.FINISHED
    # the first item was lost, the rest arrived
    assert report(pipeline, "E2ESink", "received") == EXPECTED[1:]


def test_quit_calls_do_stop_of_a_failed_task(pipeline):
    tasks = ["E2EIdleSource", "E2EFailingStart"]
    pipeline.connect(tasks)
    pipeline.start()
    assert wait_until(
        pipeline,
        lambda: report(pipeline, "E2EFailingStart", "status") == Status.PANICKING,
    )
    pipeline.quit(timeout=10)
    assert report(pipeline, "E2EFailingStart", "stopped") is True


def test_load_files_waits_for_a_slow_task(pipeline, tmp_path):
    """LoadFiles must not read the whole run into the queues (memory)."""
    n_tables, rows = 100, 20_000
    n = n_tables * rows
    words = np.zeros((n, 4), dtype=np.uint32)
    words[:, 0] = (4 << 17) | (4 << 12) | (2 << 4) | 3
    words[:, 1] = np.arange(n, dtype=np.uint32)
    words[:, 3] = 100
    filename = tmp_path / "run.bin"
    words.tofile(filename)

    pipeline.connect(["LoadFiles", "E2EStallingSink"])
    pipeline.configure({"files": [filename], "batch_size": rows})
    pipeline.start()

    assert wait_until(pipeline, lambda: report(pipeline, "E2EStallingSink", "stalled"))
    # give LoadFiles time to fill the queues (and report it)
    wait_until(pipeline, lambda: False, timeout=STALL - 1)
    assert report(pipeline, "E2EStallingSink", "tables", 0) == 0
    # unbounded, LoadFiles sends all 100 tables while the sink stalls
    loaded = report(pipeline, "LoadFiles", "count", 0) // rows
    assert 0 < loaded <= 20

    assert wait_until(pipeline, lambda: pipeline.status == Status.FINISHED, 60)
    assert report(pipeline, "E2EStallingSink", "rows") == n


def test_quit_delivers_the_backlog_of_a_slow_task(pipeline):
    tasks = ["E2EBurstSource", "E2ESlowMiddle", "E2ECountingSink"]
    pipeline.connect(tasks)
    pipeline.start()
    # the source is done quickly, the slow task still has a backlog
    assert wait_until(
        pipeline, lambda: report(pipeline, "E2EBurstSource", "sent") == BURST
    )
    assert report(pipeline, "E2ECountingSink", "count", 0) < BURST

    pipeline.quit(timeout=30)

    assert report(pipeline, "E2ECountingSink", "count") == BURST
    assert pipeline.poll() is False  # closed pipeline: nothing to poll


def test_boot_error_in_a_task_reaches_handle_error():
    """Applications (e.g. ROOTS-control) show such errors in handle_error."""
    errors = []

    class RecordingPipeline(Pipeline):
        def handle_error(self, name, err):
            errors.append((name, err.msg))
            super().handle_error(name, err)

    pipe = RecordingPipeline()
    try:
        pipe.connect(["E2EBootFails"])
        assert wait_until(pipe, lambda: pipe.status == Status.PANICKING)
        assert report(pipe, "E2EBootFails", "status") == Status.PANICKING
        assert errors and errors[0][0] == "E2EBootFails"
        assert "BootError" in errors[0][1]
        assert "cannot open firmware file" in errors[0][1]
    finally:
        pipe.quit(timeout=10)
