"""The hit grouper gives the same groups and statistics as the ROOTS grouper.

``OldGrouper`` is a copy of ``GrouperBase.add_events`` from ROOTS (and of
the ``add_events`` of its ATLAS modes, which keep a complete group open
for more gammas), working on (id, channel, timestamp) tuples. The groups
of each mode are decided by a function of the channels in the group, so
it takes that function in place of ``verify_event``.
"""

from collections import Counter, defaultdict

import numpy as np
import pyarrow as pa
import pytest

import pixie16.group as group_module
from pixie16.group import Extend, Grouper, allowed_from, _python_backend

try:
    from pixie16 import _native
except ImportError:
    _native = None

BACKENDS = [_python_backend.group_hits]
if _native is not None:
    BACKENDS.append(_native.group_hits)


class OldGrouper:
    def __init__(self, channels, is_complete, time_window, extend=None):
        self.all = list(channels)
        self.is_complete = is_complete
        self.time_window = time_window
        self.extend = extend
        self.stats = defaultdict(Counter)
        self.grouped_events = []
        self.current_event = []
        self.current_event_channels = set()

    def verify_event(self):
        return self.is_complete(frozenset(self.current_event_channels))

    def _finish_group(self):
        self.stats["verified"]["total"] += 1
        self.grouped_events.append([e[0] for e in self.current_event])
        self.current_event = []
        self.current_event_channels = set()

    def _extends(self, e):
        channels, window, reference = self.extend
        if e[1] not in channels or e[1] in self.current_event_channels:
            return False
        if reference is None:
            t = min(x[2] for x in self.current_event)
        else:
            ref = [x for x in self.current_event if x[1] == reference]
            if not ref:
                return False
            t = ref[0][2]
        return abs(e[2] - t) <= window

    def add_events(self, events):
        for e in events:
            self.stats["input"]["total"] += 1
            self.stats["input"][f"event-{e[1]}"] += 1
            if e[1] not in self.all:
                self.stats["input"]["outside-group"] += 1
                continue
            if self.verify_event():
                if self.extend is not None and self._extends(e):
                    self.current_event_channels.add(e[1])
                    self.current_event.append(e)
                    continue
                self._finish_group()
            if e[1] not in self.current_event_channels:
                if self.current_event:
                    tmin = min([x[2] for x in self.current_event])
                    if abs(e[2] - tmin) > self.time_window:
                        self.stats["time-window"]["incomplete-group"] += 1
                        self.stats["time-window"]["discarded-input"] += len(
                            self.current_event_channels
                        )
                        self.current_event = []
                        self.current_event_channels = set()
            else:
                self.stats["group"]["incomplete-group"] += 1
                self.stats["group"]["discarded-input"] += len(
                    self.current_event_channels
                )
                self.current_event = []
                self.current_event_channels = set()
            self.current_event_channels.add(e[1])
            self.current_event.append(e)
        if self.verify_event():
            self._finish_group()


def api_like(channels):
    """Channels 0 and 1, and one of 2 or 3."""
    return {0, 1} <= channels and len(channels & {2, 3}) == 1


def several_gammas(channels):
    """Channels 0 and 1, and at least one of 2, 3, 4."""
    return {0, 1} <= channels and bool(channels & {2, 3, 4})


def random_complete(seed):
    rng = np.random.default_rng(seed)
    table = rng.random(64) < 0.3
    return lambda channels: bool(table[sum(1 << c for c in channels)])


MODES = {
    "api": ([0, 1, 2, 3], api_like, None),
    "random": ([0, 1, 2, 3, 4, 5], random_complete(1), None),
    "extend-tmin": ([0, 1, 2, 3, 4], several_gammas, Extend([2, 3, 4], 100)),
    "extend-reference": ([0, 1, 2, 3, 4], several_gammas, Extend([2, 3, 4], 15, 0)),
}


def random_hits(rng, n, window=100):
    """Hits on channels 0-7 (6 and 7 are never members), with time gaps
    around the window, hits slightly out of order, repeated channels and
    clock resets."""
    channel = rng.integers(0, 8, n)
    choice = rng.integers(0, 7, n)
    gap = np.select(
        [choice == 0, choice == 1, choice == 2, choice == 3, choice == 4, choice == 5],
        [
            rng.integers(0, 20, n),
            rng.integers(window - 2, window + 3, n),
            rng.integers(0, 3 * window, n),
            rng.integers(0, window // 2, n),
            np.zeros(n, dtype=np.int64),
            -rng.integers(1, 40, n),  # slightly out of order
        ],
        default=rng.integers(1000, 5000, n),
    )
    timestamp = 10**6 + np.cumsum(gap)
    reset = rng.random(n) < 0.01
    timestamp = timestamp - np.cumsum(reset) * 10**5
    timestamp = np.maximum(timestamp, 0)
    return pa.table(
        {
            "id": pa.array(np.arange(n)),
            "channel": pa.array(channel.astype(np.uint8)),
            "timestamp": pa.array(timestamp.astype(np.uint64)),
        }
    )


def chunks(table, rng, n_chunks):
    cuts = np.sort(rng.integers(0, len(table) + 1, n_chunks - 1))
    edges = [0, *cuts.tolist(), len(table)]
    return [table.slice(a, b - a) for a, b in zip(edges, edges[1:])]


def run_old(table_chunks, channels, is_complete, window, extend):
    old = OldGrouper(channels, is_complete, window, extend)
    for chunk in table_chunks:
        old.add_events(
            list(
                zip(
                    chunk["id"].to_pylist(),
                    chunk["channel"].to_pylist(),
                    chunk["timestamp"].to_pylist(),
                )
            )
        )
    return old.grouped_events, old.stats


def merge(total, stats):
    for section, values in stats.items():
        for name, value in values.items():
            total[section][name] += value


def run_new(table_chunks, channels, is_complete, window, extend):
    grouper = Grouper(channels, is_complete, window, extend)
    groups = []
    stats = defaultdict(Counter)
    for chunk in table_chunks:
        result = grouper.add(chunk)
        ids = np.asarray(result.rows["id"])
        for rows in result.index:
            groups.append(ids[np.sort(rows[rows >= 0])].tolist())
        merge(stats, result.stats)
    return groups, stats


def as_lists(stats):
    return [(k, list(v.items())) for k, v in stats.items()]


@pytest.fixture(params=["python", "rust"])
def backend(request, monkeypatch):
    if request.param == "rust":
        if _native is None:
            pytest.skip("no Rust extension")
        monkeypatch.setattr(group_module, "_group_hits", _native.group_hits)
    else:
        monkeypatch.setattr(group_module, "_group_hits", _python_backend.group_hits)
    return request.param


@pytest.mark.parametrize("mode", sorted(MODES))
@pytest.mark.parametrize("seed", range(8))
def test_same_as_old_grouper(backend, mode, seed):
    channels, is_complete, extend = MODES[mode]
    rng = np.random.default_rng(seed)
    table = random_hits(rng, 3000)
    for n_chunks in [1, 2, 7, 60]:
        parts = chunks(table, rng, n_chunks)
        old_groups, old_stats = run_old(parts, channels, is_complete, 100, extend)
        new_groups, new_stats = run_new(parts, channels, is_complete, 100, extend)
        assert len(old_groups) > 10
        assert new_groups == old_groups
        # the order matters too: ROOTS writes the counters in this order
        assert as_lists(new_stats) == as_lists(old_stats)


def test_every_hit_its_own_chunk(backend):
    rng = np.random.default_rng(42)
    table = random_hits(rng, 500)
    parts = [table.slice(i, 1) for i in range(len(table))]
    for mode in MODES.values():
        channels, is_complete, extend = mode
        old = run_old(parts, channels, is_complete, 100, extend)
        new = run_new(parts, channels, is_complete, 100, extend)
        assert new[0] == old[0]
        assert as_lists(new[1]) == as_lists(old[1])


def test_backends_identical():
    if _native is None:
        pytest.skip("no Rust extension")
    rng = np.random.default_rng(3)
    table = random_hits(rng, 5000)
    channel = table["channel"].to_numpy()
    timestamp = table["timestamp"].to_numpy()
    for channels, is_complete, extend in MODES.values():
        allowed = allowed_from(is_complete, channels)
        members = sum(1 << c for c in channels)
        ext = (0, 0, -1)
        if extend is not None:
            ref = -1 if extend.reference is None else extend.reference
            ext = (sum(1 << c for c in extend.channels), extend.window, ref)
        for n_carried in [0, 1, 3]:
            a, b = (
                f(channel, timestamp, allowed, members, 100, n_carried, *ext)
                for f in BACKENDS
            )
            assert sorted(a) == sorted(b)
            for key in a:
                assert a[key].dtype == b[key].dtype, key
                np.testing.assert_array_equal(a[key], b[key], err_msg=key)


def test_carried_rows_keep_all_columns(backend):
    """A group split between tables keeps its traces."""
    traces = [[1, 2], [3], [4, 5, 6], [7], [8, 9]]
    first = pa.table(
        {
            "channel": pa.array([0, 1], pa.uint8()),
            "timestamp": pa.array([100, 110], pa.uint64()),
            "trace": pa.array(traces[:2], pa.list_(pa.uint16())),
        }
    )
    second = pa.table(
        {
            "channel": pa.array([2, 0, 1], pa.uint8()),
            "timestamp": pa.array([120, 5000, 5010], pa.uint64()),
            "trace": pa.array(traces[2:], pa.list_(pa.uint16())),
        }
    )
    grouper = Grouper([0, 1, 2, 3], api_like, 100)
    result = grouper.add(first)
    assert len(result) == 0
    assert grouper.pending == 2
    result = grouper.add(second)
    assert result.n_carried == 2
    assert len(result.rows) == 5
    (rows,) = result.index
    assert rows[:3].tolist() == [0, 1, 2]
    assert (rows[3:] == -1).all()
    assert result.rows["trace"].take(rows[:3]).to_pylist() == traces[:3]
    # the carried rows were counted with the first table
    assert result.stats["input"] == {
        "total": 3,
        "event-2": 1,
        "event-0": 1,
        "event-1": 1,
    }
    assert grouper.pending == 2
    grouper.reset()
    assert grouper.pending == 0
    assert grouper.pending_rows is None


def test_carried_rows_with_other_columns(backend):
    """The next table may have columns the carried rows do not have."""
    grouper = Grouper([0, 1, 2, 3], api_like, 100)
    grouper.add(
        pa.table(
            {
                "channel": pa.array([0], pa.uint8()),
                "timestamp": pa.array([100], pa.uint64()),
            }
        )
    )
    result = grouper.add(
        pa.table(
            {
                "channel": pa.array([1, 3], pa.uint8()),
                "timestamp": pa.array([120, 130], pa.uint64()),
                "energy": pa.array([7, 8], pa.uint16()),
            }
        )
    )
    assert result.rows["energy"].to_pylist() == [None, 7, 8]
    assert result.index[0][[0, 1, 3]].tolist() == [0, 1, 2]


def test_empty_table(backend):
    grouper = Grouper([0, 1, 2, 3], api_like, 100)
    empty = pa.table(
        {"channel": pa.array([], pa.uint8()), "timestamp": pa.array([], pa.uint64())}
    )
    result = grouper.add(empty)
    assert result.index.shape == (0, 16)
    assert result.stats == {}
    assert grouper.pending == 0


def test_time_window_is_inclusive(backend):
    table = pa.table(
        {
            "channel": pa.array([0, 1, 2, 0, 1, 2], pa.uint8()),
            "timestamp": pa.array([0, 50, 100, 1000, 1050, 1101], pa.uint64()),
        }
    )
    result = Grouper([0, 1, 2, 3], api_like, 100).add(table)
    assert result.index[:, :3].tolist() == [[0, 1, 2]]
    assert result.stats["time-window"] == {
        "incomplete-group": 1,
        "discarded-input": 2,
    }


def test_closed_at(backend):
    table = pa.table(
        {
            "channel": pa.array([0, 1, 2, 0, 1, 3], pa.uint8()),
            "timestamp": pa.array([0, 10, 20, 30, 40, 50], pa.uint64()),
        }
    )
    result = Grouper([0, 1, 2, 3], api_like, 100).add(table)
    assert result.closed_at.tolist() == [3, 6]
    assert result.counters == [
        (0, 0, "input", "total", 6),
        (0, 1, "input", "event-0", 2),
        (1, 1, "input", "event-1", 2),
        (2, 1, "input", "event-2", 1),
        (3, 3, "verified", "total", 2),
        (5, 1, "input", "event-3", 1),
    ]


def test_allowed_from():
    allowed = allowed_from(api_like, [0, 1, 2, 3])
    assert allowed.shape == (65536,)
    assert allowed.sum() == 2
    assert allowed[0b0111] and allowed[0b1011]
    assert not allowed[0b1111]


def test_bad_arguments():
    with pytest.raises(ValueError, match="channel 16"):
        Grouper([0, 16], api_like, 100)
    with pytest.raises(ValueError, match="65536"):
        Grouper([0, 1], np.zeros(10, dtype=bool), 100)
