import matplotlib

matplotlib.use("Agg")

from matplotlib import pyplot as plt  # noqa: E402
from matplotlib.backends.backend_pdf import PdfPages  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import pyarrow as pa  # noqa: E402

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


def make_events(traces, channel=0, **columns):
    """A DataFrame like the one from read.read_list_mode_data."""
    trace = pa.array([np.asarray(t) for t in traces], type=pa.large_list(pa.uint16()))
    data = {
        "channel": np.full(len(traces), channel, dtype=np.uint8),
        "CFD_error": np.zeros(len(traces), dtype=bool),
        **columns,
        "trace": pd.arrays.ArrowExtensionArray(trace),
    }
    return pd.DataFrame(data)


def make_cfd_events(heights, M=500, start=200):
    traces = []
    for h in heights:
        trace = np.full(M, 100, dtype=np.uint16)
        trace[start:] += h
        traces.append(trace)
    return make_events(traces)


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
        # filter output is aligned with the trace, the first (2L+G-1)
        # FPGA cycles = 145 samples are NaN
        assert len(ff[0].get_ydata()) == 500
        assert np.isnan(ff[0].get_ydata()).sum() == (2 * 10 + 10 - 1) * 5
        # FastThresh is compared with the sums, the filter is normalised by L
        threshold = [line for line in ax.lines if line.get_label() == "FF Threshold"]
        assert threshold[0].get_ydata()[0] == 100 / 10
        plt.close(fig)

    def test_cfd_marks_stay_with_their_trace(self):
        """A trace without CFD time must not shift/drop the following traces."""
        events = make_cfd_events([1000, 0, 2000])
        _, cfdtime, _, _ = pixie16.analyze.calculate_CFD(
            pixie16.read.traces(events),
            CFD_threshold=10,
            # FastThresh / FastLength
            FF_threshold=10,
            Lf=0.1,
            Gf=0.1,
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


class TestFilterEvents:
    def test_first_n(self):
        df = make_cfd_events([1, 2, 3, 4])
        assert len(pixie16.plot.filter_events(df, 2)) == 2
        assert pixie16.plot.filter_events(df, 2)["trace"].tolist()[0][300] == 101

    def test_random_n(self):
        df = make_cfd_events([1, 2, 3, 4])
        assert len(pixie16.plot.filter_events(df, 3, randomize=True)) == 3

    def test_all(self):
        df = make_cfd_events([1, 2])
        assert pixie16.plot.filter_events(df) is df
        assert len(pixie16.plot.filter_events(df, 10)) == 2


class TestEnergySums:
    def settings(self):
        return FakeSettings(SlowFilterRange=1, SlowLength=[20], SlowGap=[10])

    def stats(self):
        return {"live_time": {0: 1.0}}

    def events(self, n=3, M=1000):
        traces = []
        for i in range(n):
            trace = np.full(M, 100, dtype=np.uint16)
            trace[400 + i :] += 1000
            traces.append(trace)
        sums = np.array([20000, 1000, 2000], dtype=np.uint32)
        return make_events(
            traces,
            Esum_trailing=np.full(n, sums[0]),
            Esum_leading=np.full(n, sums[1]),
            Esum_gap=np.full(n, sums[2]),
        )

    def test_plots(self):
        fig, ax = plt.subplots()
        pixie16.plot.energy_sums(
            self.events(), self.settings(), self.stats(), persistent=False, ax=ax
        )
        assert len(ax.lines) >= 3
        plt.close(fig)

    def test_needs_energy_sums(self, capsys):
        events = make_cfd_events([1000])
        pixie16.plot.energy_sums(events, self.settings(), self.stats())
        assert "energy sums" in capsys.readouterr().out

    def test_different_trace_lengths(self, capsys):
        events = self.events()
        events = pd.concat([events, self.events(M=500)], ignore_index=True)
        pixie16.plot.energy_sums(events, self.settings(), self.stats())
        assert "different lengths" in capsys.readouterr().out
