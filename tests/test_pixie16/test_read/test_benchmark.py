"""Benchmarks for list-mode data reading.

Run with:
    pytest tests/test_pixie16/test_read/test_benchmark.py -v

Save a baseline after reviewing results:
    pytest tests/test_pixie16/test_read/test_benchmark.py \
        --benchmark-save=baseline \
        --benchmark-storage=tests/test_pixie16/test_read/.benchmarks/

Compare against a saved baseline:
    pytest tests/test_pixie16/test_read/test_benchmark.py \
        --benchmark-compare=baseline \
        --benchmark-storage=tests/test_pixie16/test_read/.benchmarks/

The decoder benchmarks run once per backend and store the throughput in
MB/s in ``extra_info``. Targets for the columnar decoder (to numpy
columns), on a machine with good memory bandwidth:

- Rust backend: at least 1 GB/s on header-only data
- Python backend, all events of the same length: at least 1 GB/s
- Python backend, events of different lengths: at least 100 MB/s

The tests do not assert these numbers, since shared CI machines vary.
"""

from pathlib import Path

import numpy as np
import pytest

import pixie16.read

pytest.importorskip("pytest_benchmark")

BENCHMARK_FILE = (
    Path(__file__).parent.parent.parent
    / "files"
    / "bin"
    / "pixie16_binary_data-full.bin"
)

N_EVENTS = 1_000_000


@pytest.fixture(scope="module")
def benchmark_file():
    if not BENCHMARK_FILE.exists():
        pytest.skip(f"Benchmark file not found: {BENCHMARK_FILE}")
    return BENCHMARK_FILE


def _header_words(n, channels, header_length=4, trace_length=0, seed=0):
    """n events cycling through channels, with increasing timestamps."""
    rng = np.random.default_rng(seed)
    trace_words = trace_length // 2
    length = header_length + trace_words
    events = np.zeros((n, length), dtype=np.uint32)
    channel = np.asarray(channels, dtype=np.uint32)[np.arange(n) % len(channels)]
    events[:, 0] = (
        (np.uint32(length) << 17)
        | (np.uint32(header_length) << 12)
        | (np.uint32(2) << 4)
        | channel
    )
    ts = np.cumsum(rng.integers(1, 1000, n, dtype=np.uint64))
    events[:, 1] = ts & 0xFFFFFFFF
    events[:, 2] = (ts >> 32) | (rng.integers(1, 7, n, dtype=np.uint32) << 29)
    events[:, 3] = (np.uint32(trace_length) << 16) | rng.integers(
        0, 1 << 15, n, dtype=np.uint32
    )
    if trace_words:
        events[:, header_length:] = rng.integers(
            0, 1 << 30, (n, trace_words), dtype=np.uint32
        )
    return events.ravel()


@pytest.fixture(scope="module")
def header_only_words():
    """Header-only events (the fast path of the Python backend)."""
    return _header_words(N_EVENTS, channels=range(16))


@pytest.fixture(scope="module")
def mixed_length_words():
    """Events of different lengths (the general path of the Python backend)."""
    parts = [
        _header_words(N_EVENTS // 2, channels=[0, 1], seed=1),
        _header_words(N_EVENTS // 2, channels=[2, 3], header_length=8, seed=2),
    ]
    events = [p.reshape(-1, length) for p, length in zip(parts, (4, 8))]
    # interleave events of both channel groups
    out = []
    for a, b in zip(np.array_split(events[0], 1000), np.array_split(events[1], 1000)):
        out += [a.ravel(), b.ravel()]
    return np.concatenate(out)


@pytest.fixture(scope="module")
def trace_words():
    """Events with 250-sample traces."""
    return _header_words(N_EVENTS // 10, channels=range(4), trace_length=250)


def _decode_benchmark(benchmark, words, **kwargs):
    result = benchmark(pixie16.read.decode, words, **kwargs)
    benchmark.extra_info["MB/s"] = words.nbytes / 1e6 / benchmark.stats["mean"]
    return result


@pytest.mark.usefixtures("backend")
class TestDecode:
    def test_header_only(self, benchmark, header_only_words):
        result = _decode_benchmark(benchmark, header_only_words)
        assert len(result.columns["channel"]) == N_EVENTS

    def test_mixed_lengths(self, benchmark, mixed_length_words):
        result = _decode_benchmark(benchmark, mixed_length_words)
        assert len(result.columns["channel"]) == N_EVENTS

    def test_traces(self, benchmark, trace_words):
        result = _decode_benchmark(benchmark, trace_words)
        assert len(result.trace_values) == N_EVENTS // 10 * 250

    def test_header_only_to_pandas(self, benchmark, header_only_words):
        def run():
            return pixie16.read.decode(header_only_words).to_pandas()

        result = benchmark(run)
        benchmark.extra_info["MB/s"] = (
            header_only_words.nbytes / 1e6 / benchmark.stats["mean"]
        )
        assert len(result) == N_EVENTS


def test_read_list_mode_data_benchmark(benchmark, benchmark_file):
    result = benchmark(pixie16.read.read_list_mode_data, [benchmark_file])
    assert len(result) > 0


def test_events_generator_benchmark(benchmark, benchmark_file):
    result = benchmark(
        lambda: list(pixie16.read.events_from_files_generator([benchmark_file]))
    )
    assert len(result) > 0


@pytest.mark.usefixtures("backend")
def test_load_files_and_sort_benchmark(benchmark, header_only_words, tmp_path):
    """LoadFiles then SortEvents, in one process (no pipeline overhead)."""
    from unittest import mock

    from pixie16.pipeline.tasks import LoadFiles, SortEvents

    filename = tmp_path / "data.bin"
    header_only_words.tofile(filename)

    def run():
        load = LoadFiles()
        load.do_init()
        load.do_configure({"files": [filename], "batch_size": 50_000})
        load.do_start()
        load.report = load.print = load.send_finished = mock.Mock()
        sort = SortEvents()
        sort.do_init()
        sort.do_configure({"sort_size": 50_000, "sort_number_to_sort": 48_000})
        sort._is_final = False
        rows = []
        sort.send = lambda table: rows.append(len(table))
        while not load.done:
            table = load.do_work(None)
            if table is not None:
                sort.do_work(table)
        sort.do_stop()
        return sum(rows)

    n = benchmark(run)
    benchmark.extra_info["MB/s"] = (
        header_only_words.nbytes / 1e6 / benchmark.stats["mean"]
    )
    assert n == N_EVENTS
