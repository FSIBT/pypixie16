"""Tests for the scope's PersistenceHistogram."""

import numpy as np
import pytest

pytest.importorskip("fast_histogram")

from pixie16.ui.scope.persistence_histogram import PersistenceHistogram  # noqa: E402


def test_counts_are_kept_when_range_grows():
    hist = PersistenceHistogram(x_bins=50, y_bins=40)
    t = np.arange(100, dtype=float)

    hist.add_trace(t, np.full(100, 100.0))
    assert hist.histogram.sum() == 100

    # A larger trace (and a longer time axis) widens both ranges
    t2 = np.arange(200, dtype=float)
    hist.add_trace(t2, np.full(200, 1000.0))

    assert hist.histogram.sum() == 300
    # The first trace's counts still sit at amplitude 100, not wherever
    # their old bin index points to in the new range
    y_edges = np.linspace(*hist.y_range, hist.y_bins + 1)
    row = np.searchsorted(y_edges, 100.0, side="right") - 1
    assert hist.histogram[row].sum() == 100


def test_negative_traces_fall_inside_the_range():
    hist = PersistenceHistogram(x_bins=20, y_bins=20)
    t = np.arange(10, dtype=float)
    trace = np.linspace(-500.0, -100.0, 10)

    hist.add_trace(t, trace)

    assert hist.y_range[0] < -500.0
    assert hist.y_range[1] > -100.0
    assert hist.histogram.sum() == 10


def test_flat_zero_trace_is_counted():
    hist = PersistenceHistogram(x_bins=10, y_bins=10)
    hist.add_trace(np.arange(5, dtype=float), np.zeros(5))
    assert hist.histogram.sum() == 5
