import time
from unittest import mock

import numpy as np
import pyarrow as pa
import pytest

import pixie16
from pixie16.pipeline import UnixTime

FILE = "tests/files/bin/pixie16_binary_data-00.bin"


class OldLoop:
    """The per-event loop of SortEvents before 5.0 (frozen reference)."""

    def __init__(self, start_time, all_start_times):
        self.start_time = start_time
        self.all_start_times = all_start_times
        self.first_event_timestamp = None
        self.last_event_timestamp = 0
        self.number_of_resets = 0
        self.report_times = [start_time]

    def add(self, timestamps_ns):
        out = []
        if self.first_event_timestamp is None and len(timestamps_ns):
            self.first_event_timestamp = int(timestamps_ns[0]) * 1e-9
        for t in timestamps_ns:
            ts = int(t) * 1e-9
            if ts + 20 < self.last_event_timestamp:
                self.number_of_resets += 1
                if self.all_start_times is None:
                    self.start_time = time.time()
                elif isinstance(self.all_start_times, list | tuple):
                    if self.number_of_resets >= len(self.all_start_times):
                        self.start_time += (
                            self.last_event_timestamp - self.first_event_timestamp
                        ) + 35
                    else:
                        self.start_time = self.all_start_times[self.number_of_resets]
                elif isinstance(self.all_start_times, int | float):
                    self.start_time += (
                        self.last_event_timestamp - self.first_event_timestamp
                    ) + self.all_start_times
                    self.report_times.append(self.start_time)
                self.first_event_timestamp = ts
            out.append(self.start_time + ts - self.first_event_timestamp)
            self.last_event_timestamp = ts
        return out


def timestamps_with_resets(rng, n_segments=4, n=500):
    """Increasing timestamps (ns, uint64) that restart near 0 several times."""
    segments = []
    for _ in range(n_segments):
        start = int(rng.integers(0, 5e9))
        steps = rng.integers(1, 2e8, n)  # up to 0.2 s between events
        segments.append(start + np.cumsum(steps))
    return np.concatenate(segments).astype(np.uint64)


@pytest.mark.parametrize(
    "all_start_times",
    [[1.7e9, 1.7e9 + 500, 1.7e9 + 1000, 1.7e9 + 2000], [1.7e9, 1.7e9 + 500], 35.0, 0],
    ids=["list", "short list", "pause", "int pause"],
)
@pytest.mark.parametrize("seed", [1, 2])
def test_unix_time_matches_old_loop(all_start_times, seed):
    rng = np.random.default_rng(seed)
    ts = timestamps_with_resets(rng)
    old = OldLoop(1.7e9, all_start_times)
    new = UnixTime(1.7e9, all_start_times)
    # random chunks, also empty ones and resets at the start of a chunk
    cuts = np.sort(rng.integers(0, len(ts), 30))
    cuts = np.unique(np.concatenate([cuts, [500, 1000, 1500]]))
    expected, got = [], []
    for chunk in np.split(ts, cuts):
        expected += old.add(chunk)
        got.append(new.add(chunk))
    got = np.concatenate(got)
    assert got.dtype == np.float64
    np.testing.assert_array_equal(got, np.array(expected))
    assert new.number_of_resets == old.number_of_resets == 3
    assert new.report_times == old.report_times


def test_unix_time_without_start_times_uses_the_clock():
    ts = np.array([100e9, 101e9, 1e9, 2e9], dtype=np.uint64)
    unix = UnixTime(1000.0, None)
    with mock.patch("time.time", return_value=5000.0):
        out = unix.add(ts)
    np.testing.assert_allclose(out, [1000, 1001, 5000, 5001])


def make_task(sort_size=100, number_to_sort=80):
    task = pixie16.pipeline.tasks.SortEvents()
    task.do_init()
    task._is_final = False
    task.send = mock.Mock()
    task.do_configure(
        {
            "sort_size": sort_size,
            "sort_number_to_sort": number_to_sort,
            "sort_start_time": 1.7e9,
        }
    )
    return task


def sent_tables(task):
    return [call[0][0] for call in task.send.call_args_list]


def test_works_without_configuration():
    task = pixie16.pipeline.tasks.SortEvents()
    task.do_init()
    task._is_final = False
    task.send = mock.Mock()
    events = pixie16.read.decode(np.fromfile(FILE, dtype="<u4"), all_groups=True).table
    task.do_work(events)
    task.do_stop()
    out = pa.concat_tables(sent_tables(task))
    assert len(out) == len(events)


def test_sends_sorted_tables_with_chunk_timestamp():
    events = pixie16.read.decode(np.fromfile(FILE, dtype="<u4"), all_groups=True).table
    task = make_task()
    for start in range(0, len(events), 37):
        task.do_work(events.slice(start, 37))
    task.do_stop()

    tables = sent_tables(task)
    assert all(len(t) == 80 for t in tables[:-1])
    out = pa.concat_tables(tables)
    assert len(out) == len(events)
    assert out.column_names == events.column_names + ["chunk_timestamp"]
    for t in tables:
        times = t["chunk_timestamp"].to_numpy()
        assert (np.diff(times) >= 0).all()
    # chunk_timestamp is the Unix time of each event
    expected = UnixTime(1.7e9).add(events["timestamp"].to_numpy())
    order = np.argsort(expected, kind="stable")
    assert sorted(out["chunk_timestamp"].to_pylist()) == expected[order].tolist()


def test_hold_back_sort_matches_old_task():
    """Same rows in the same order as the list based task (stable sort)."""
    rng = np.random.default_rng(3)
    ts = np.cumsum(rng.integers(0, 1e6, 1000)).astype(np.uint64)
    jitter = rng.integers(0, 5e6, 1000).astype(np.uint64)  # out of order
    ts = ts + jitter
    table = pa.table({"timestamp": ts, "row": np.arange(1000)})

    task = make_task(sort_size=100, number_to_sort=80)
    for start in range(0, 1000, 64):
        task.do_work(table.slice(start, 64))
    task.do_stop()
    got = pa.concat_tables(sent_tables(task))["row"].to_pylist()

    # the old task: append, and while more than sort_size are held,
    # sort (stable) and send the first number_to_sort
    old = OldLoop(1.7e9, None)
    held, expected = [], []
    for start in range(0, 1000, 64):
        chunk = ts[start : start + 64]
        times = old.add(chunk)
        held += list(zip(times, range(start, start + len(chunk))))
        while len(held) > 100:
            held.sort(key=lambda x: x[0])
            expected += [r for _, r in held[:80]]
            held = held[80:]
    held.sort(key=lambda x: x[0])
    expected += [r for _, r in held]
    assert got == expected


def test_empty_input_is_ignored():
    task = make_task()
    assert task.do_work(None) is None
    events = pixie16.read.decode(np.fromfile(FILE, dtype="<u4"), all_groups=True).table
    assert task.do_work(events.slice(0, 0)) is None
    task.do_stop()
    task.send.assert_not_called()


def test_configure_keeps_the_reset_state():
    task = make_task()
    task.unix_time.number_of_resets = 2
    task.do_configure({"sort_start_time": 5.0, "sort_all_start_time": 30.0})
    assert task.unix_time.number_of_resets == 2
    assert task.unix_time.start_time == 5.0
    assert task.report_times == [5.0]
