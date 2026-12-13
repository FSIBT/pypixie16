"""Benchmark of the hit grouper, once per backend.

Run with:
    pytest tests/test_pixie16/test_group_benchmark.py -v

The throughput in million hits/s is stored in ``extra_info``. On real
API data (6.3 million hits) the Rust backend groups about 100 million
hits/s and the Python backend about 4 million hits/s.
"""

import numpy as np
import pyarrow as pa
import pytest

import pixie16.group as group_module
from pixie16.group import Grouper, _python_backend

pytest.importorskip("pytest_benchmark")

N_HITS = 1_000_000
MEMBERS = [9, 4, 5, 12, 13, 14, 15]


def complete(channels):
    return (
        9 in channels and {12, 13, 14, 15} <= channels and len(channels & {4, 5}) == 1
    )


@pytest.fixture(scope="module")
def hits():
    """Groups of the API mode (alpha, a gamma, four corners) with some
    noise hits, 10 µs apart."""
    rng = np.random.default_rng(0)
    n_groups = N_HITS // 7
    channel = np.empty((n_groups, 7), dtype=np.uint8)
    channel[:, :5] = [9, 12, 13, 14, 15]
    channel[:, 5] = rng.choice([4, 5], n_groups)
    channel[:, 6] = rng.integers(0, 16, n_groups)
    timestamp = np.arange(n_groups, dtype=np.uint64)[:, None] * 10_000 + rng.integers(
        0, 300, (n_groups, 7)
    ).astype(np.uint64)
    timestamp.sort(axis=1)
    return pa.table({"channel": channel.ravel(), "timestamp": timestamp.ravel()})


@pytest.mark.performance
@pytest.mark.parametrize("backend", ["rust", "python"])
def test_group_benchmark(benchmark, hits, backend, monkeypatch):
    if backend == "rust":
        native = pytest.importorskip("pixie16._native")
        monkeypatch.setattr(group_module, "_group_hits", native.group_hits)
    else:
        monkeypatch.setattr(group_module, "_group_hits", _python_backend.group_hits)
    allowed = group_module.allowed_from(complete, MEMBERS)

    def run():
        return Grouper(MEMBERS, allowed, 1200).add(hits)

    result = benchmark(run)
    assert len(result) > N_HITS // 8
    benchmark.extra_info["Mhits_per_s"] = len(hits) / benchmark.stats["mean"] / 1e6
