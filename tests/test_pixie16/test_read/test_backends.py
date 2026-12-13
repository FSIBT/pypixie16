"""The Rust and numpy backends give identical results for any input."""

from pathlib import Path

import numpy as np
import pytest

from pixie16.read.list_mode import _python_backend

from listmode_helpers import make_event_words, random_events

native = pytest.importorskip("pixie16._native")

BIN = Path(__file__).parent.parent.parent / "files" / "bin"


def run_both(words, clock_ns=10, check_consistency=True, max_events=None, table=None):
    if table is None:
        table = np.zeros(4096, dtype=np.uint32)
    table_py, table_rs = table.copy(), table.copy()
    words = np.ascontiguousarray(words, dtype=np.uint32)
    py = _python_backend.decode_words(
        words, clock_ns, table_py, check_consistency, max_events
    )
    rs = native.decode_words(words, clock_ns, table_rs, check_consistency, max_events)
    assert sorted(py) == sorted(rs)
    for key in py:
        a, b = py[key], rs[key]
        if isinstance(a, np.ndarray):
            assert a.dtype == b.dtype, key
            np.testing.assert_array_equal(a, b, err_msg=key)
        else:
            assert a == b, key
    np.testing.assert_array_equal(table_py, table_rs)
    return py


@pytest.mark.parametrize("name", sorted(p.name for p in BIN.glob("*.bin")))
def test_files(name):
    run_both(np.fromfile(BIN / name, dtype=np.uint32))


@pytest.mark.parametrize("seed", range(10))
@pytest.mark.parametrize("max_events", [None, 0, 3, 40])
def test_synthetic(seed, max_events):
    rng = np.random.default_rng(seed)
    words, _ = random_events(rng, 60)
    run_both(words, max_events=max_events)
    # every truncation, so incomplete events are covered
    for cut in range(1, 30):
        run_both(words[:-cut], max_events=max_events)


@pytest.mark.parametrize("seed", range(10))
def test_single_layout(seed):
    rng = np.random.default_rng(seed)
    layouts = [{0: {}}, {1: {"esum": True}}, {8: {"trace": 10}}, {7: {"qdc": True}}]
    words, _ = random_events(rng, 30, layouts[seed % len(layouts)])
    run_both(words)
    run_both(words[:-1])


@pytest.mark.parametrize("seed", range(50))
@pytest.mark.parametrize("check_consistency", [True, False])
def test_damaged(seed, check_consistency):
    rng = np.random.default_rng(seed)
    words, _ = random_events(rng, 40)
    for _ in range(int(rng.integers(1, 6))):
        pos = int(rng.integers(0, len(words)))
        if rng.random() < 0.5:
            words[pos] = int(rng.integers(0, 2**32))
        else:
            # flip one bit of the header lengths
            words[pos] ^= 1 << int(rng.integers(12, 31))
    run_both(words, check_consistency=check_consistency)


@pytest.mark.parametrize("seed", range(20))
def test_random_words(seed):
    rng = np.random.default_rng(seed)
    run_both(rng.integers(0, 2**32, 200, dtype=np.uint32))


def test_prefilled_table():
    a = make_event_words(3, 2, 0, 1, 10, trace=np.arange(4))
    b = make_event_words(3, 2, 0, 1, 10, trace=np.arange(6))
    table = np.zeros(4096, dtype=np.uint32)
    run_both(a, table=table)
    table[0x023] = (int(a[0]) >> 12) & 0x7FFFF
    result = run_both(b, table=table)
    assert result["error"][0] == _python_backend.ERROR_INCONSISTENT


def test_mixed_lengths_on_one_channel():
    events = [
        make_event_words(3, 2, 0, 1, 10, trace=np.arange(2 * (i % 3)))
        for i in range(10)
    ]
    words = np.concatenate(events)
    run_both(words, check_consistency=False)
    run_both(words, check_consistency=True)


@pytest.mark.parametrize("clock_ns", [1, 8, 10])
def test_clock(clock_ns):
    rng = np.random.default_rng(0)
    words, _ = random_events(rng, 20)
    run_both(words, clock_ns=clock_ns)


def test_empty():
    run_both(np.zeros(0, dtype=np.uint32))


def test_negative_max_events():
    with pytest.raises(ValueError):
        native.decode_words(
            np.zeros(4, np.uint32), 10, np.zeros(4096, np.uint32), True, -1
        )
    with pytest.raises(ValueError):
        _python_backend.decode_words(
            np.zeros(4, np.uint32), 10, np.zeros(4096, np.uint32), True, -1
        )
