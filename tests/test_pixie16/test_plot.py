import matplotlib

matplotlib.use("Agg")

from matplotlib import pyplot as plt  # noqa: E402
from matplotlib.backends.backend_pdf import PdfPages  # noqa: E402
import numpy as np  # noqa: E402

import pixie16  # noqa: E402


class TestAdvindexingRoll:
    def test_roll(self):
        A = np.arange(12).reshape(3, 4)
        r = np.array([0, 1, -1])
        out = pixie16.plot.advindexing_roll(A, r)
        for row, shift, expected in zip(A, r, out):
            assert np.array_equal(np.roll(row, shift), expected)

    def test_does_not_modify_input(self):
        A = np.arange(12).reshape(3, 4)
        r = np.array([0, 1, -1])
        pixie16.plot.advindexing_roll(A, r)
        assert np.array_equal(r, [0, 1, -1])


class TestMCA:
    def test_given_ax_and_pdf(self, tmp_path):
        data = np.arange(64)
        fig, ax = plt.subplots()
        with PdfPages(tmp_path / "mca.pdf") as pdf:
            pixie16.plot.MCA(data, ax=ax, rebin=4, title="test", pdf=pdf)
            assert pdf.get_pagecount() == 1
        assert len(ax.lines) == 1
        assert len(ax.lines[0].get_ydata()) == 16
        plt.close(fig)

    def test_no_ax_and_pdf(self, tmp_path):
        with PdfPages(tmp_path / "mca.pdf") as pdf:
            pixie16.plot.MCA(np.arange(64), pdf=pdf)
            assert pdf.get_pagecount() == 1


class FakeSettings:
    """Minimal stand-in for read.Settings (only get_by_name)."""

    def __init__(self, **values):
        self.values = values

    def get_by_name(self, name):
        return self.values[name]


def make_cfd_events(heights, M=500, start=200):
    events = []
    for h in heights:
        trace = np.full(M, 100, dtype=np.int64)
        trace[start:] += h
        events.append(pixie16.read.Event(channel=0, trace=trace))
    return events


def make_cfd_settings(fast_length=10, fast_gap=10):
    """Fast filter lengths are given in FPGA cycles, as in a settings file."""
    return FakeSettings(
        CFDThresh=[10],
        FastLength=[fast_length],
        FastGap=[fast_gap],
        FastThresh=[100],
    )


class TestCFD:
    def test_fast_filter_lengths_in_fpga_cycles(self):
        """FastLength/FastGap (FPGA cycles) must not be interpreted as us."""
        fig, ax = plt.subplots()
        pixie16.plot.CFD(
            make_cfd_events([1000]), make_cfd_settings(10, 10), ax=ax, plot_options="FF"
        )
        ff = [line for line in ax.lines if line.get_label() == "Fast Filter"]
        assert len(ff) == 1
        # filter output is shorter by (2L+G-1) FPGA cycles = 145 samples
        assert len(ff[0].get_ydata()) == 500 - (2 * 10 + 10 - 1) * 5
        plt.close(fig)

    def test_cfd_marks_stay_with_their_trace(self):
        """A trace without CFD time must not shift/drop the following traces."""
        events = make_cfd_events([1000, 0, 2000])
        _, cfdtime, _, _ = pixie16.analyze.calculate_CFD(
            np.array([e.trace for e in events]),
            CFD_threshold=10,
            FF_threshold=100,
            Lf=0.1,
            Gf=0.1,
            FF_delay=20,
            w=0.3125,
        )
        assert cfdtime[1] is None

        fig, ax = plt.subplots()
        pixie16.plot.CFD(events, make_cfd_settings(), ax=ax, plot_options="CFD")
        cfd_lines = [line for line in ax.lines if line.get_label() == "CFD"]
        assert len(cfd_lines) == 3
        marks = [line for line in ax.lines if line.get_marker() == "."]
        assert [m.get_xdata()[0] for m in marks] == [cfdtime[0], cfdtime[2]]
        plt.close(fig)
