import numpy as np
import pytest

import pixie16


def calculate_groups(N, groupsize):
    result = []
    j = 0
    n = 0
    for i in range(N):
        n += i
        j += 1
        if j == groupsize:
            result.append(n)
            j = 0
            n = 0
            continue
    return np.array(result)


class TestEnsure2DArray:
    def test_no_arg(self):
        @pixie16.analyze.ensure_2d_array
        def f():
            return True

        with pytest.raises(TypeError):
            f()

    def test_wrong_arg(self):
        @pixie16.analyze.ensure_2d_array
        def f(x):
            return True

        with pytest.raises(TypeError):
            f(0)

    def test_convert(self):
        @pixie16.analyze.ensure_2d_array
        def f(x):
            return len(x.shape) == 2

        assert f(np.arange(4))

    def test_no_convert(self):
        @pixie16.analyze.ensure_2d_array
        def f(x):
            return len(x.shape) == 2

        assert f(np.arange(10).reshape(5, 2))

    def test_list_output_1D(self):
        """A list with one entry per trace is reduced to the first entry."""

        @pixie16.analyze.ensure_2d_array
        def f(x):
            return [np.array([1, 2, 3]) for _ in x]

        assert np.array_equal(f(np.arange(4)), [1, 2, 3])

    def test_tuple_output_1D(self):
        """A tuple of return values is returned as a tuple, not a generator."""

        @pixie16.analyze.ensure_2d_array(keep=(1,))
        def f(x):
            return x * 2, [0]

        out = f(np.arange(4))
        assert isinstance(out, tuple)
        a, b = out
        assert np.array_equal(a, np.arange(4) * 2)
        assert b == [0]


def make_step_traces(N=2, M=500, start=200, baseline=100, height=1000):
    """Synthetic traces (2 ns samples) with a step at sample `start`."""
    traces = np.full((N, M), baseline, dtype=np.int64)
    traces[:, start:] += height
    return traces


class TestGetFastTriggerIndex:
    def test_1D(self):
        trace = np.array([0, 0, 5, 5, 0, 0, 5, 5])
        out = pixie16.analyze.get_fast_trigger_index(trace, threshold=3)
        assert np.array_equal(out, [2, 6])

    def test_2D(self):
        traces = np.array([[0, 0, 5, 5, 0, 0, 5, 5], [0, 5, 5, 5, 5, 5, 5, 5]])
        out = pixie16.analyze.get_fast_trigger_index(traces, threshold=3)
        assert len(out) == 2
        assert np.array_equal(out[0], [2, 6])
        assert np.array_equal(out[1], [1])


class TestCalculateCFD:
    def test_1D_matches_2D(self):
        traces = make_step_traces(N=1)
        kwargs = dict(CFD_threshold=10, FF_threshold=10, Lf=0.1, Gf=0.1)
        CFD2, cfdtime2, FF2, IDXerr2 = pixie16.analyze.calculate_CFD(traces, **kwargs)
        CFD1, cfdtime1, FF1, IDXerr1 = pixie16.analyze.calculate_CFD(
            traces[0], **kwargs
        )
        assert np.array_equal(CFD1, CFD2[0])
        assert np.array_equal(FF1, FF2[0])
        assert cfdtime1 == cfdtime2[0]
        assert cfdtime1 is not None
        assert IDXerr1 == IDXerr2 == []

    def test_default_thresholds(self):
        """The default (None) thresholds must not raise."""
        traces = make_step_traces(N=2)
        CFD, cfdtime, FF, IDXerr = pixie16.analyze.calculate_CFD(traces, Lf=0.1, Gf=0.1)
        assert CFD.shape[0] == 2
        assert len(cfdtime) == 2
        assert all(t is not None for t in cfdtime)
        assert IDXerr == []


class TestCalculateFilter:
    def test_step_response(self):
        """A step of height h gives a plateau of 5*h (5 samples per FPGA cycle)."""
        traces = make_step_traces(N=2, M=500, start=200, baseline=100, height=10)
        out = pixie16.analyze.calculate_filter(traces, L=0.1, G=0.05)
        L, G = 10, 5
        # output is shorter by (2L+G-1) FPGA cycles, at 2 ns per sample
        assert out.shape == (2, 500 - (2 * L + G - 1) * 5)
        # baseline region: 0
        assert np.all(out[:, :75] == 0)
        # maximum: full step in the trailing sum and none in the leading sum
        assert out.max() == pytest.approx(5 * 10)

    def test_1D(self):
        traces = make_step_traces(N=1)
        out2 = pixie16.analyze.calculate_filter(traces, L=0.1, G=0.05)
        out1 = pixie16.analyze.calculate_filter(traces[0], L=0.1, G=0.05)
        assert np.array_equal(out1, out2[0])

    @pytest.mark.parametrize("L", [0.29, 0.57, 0.07])
    def test_rounding(self, L):
        """L in us is rounded (not truncated) to FPGA cycles."""
        traces = make_step_traces(N=1, M=1000)
        out = pixie16.analyze.calculate_filter(traces, L=L, G=0.02)
        Lc = round(L * 100)
        assert out.shape[1] == 1000 - (2 * Lc + 2 - 1) * 5

    def test_too_short(self):
        with pytest.raises(AssertionError):
            pixie16.analyze.calculate_filter(make_step_traces(N=1), L=0.001)

    @pytest.mark.parametrize("filter_range", [1, 2])
    def test_filter_range(self, filter_range):
        """L, G are in us also for filter_range > 0: same timing and amplitude."""
        traces = make_step_traces(N=1, M=1000, start=400, baseline=100, height=10)
        out0 = pixie16.analyze.calculate_filter(traces, L=0.2, G=0.08)
        out = pixie16.analyze.calculate_filter(
            traces, L=0.2, G=0.08, filter_range=filter_range
        )
        # the output is shorter by (2L+G-1) decimated steps
        d = 2**filter_range
        assert out.shape[1] == 1000 - (48 // d - 1) * 5 * d
        # same plateau height
        assert out.max() == pytest.approx(out0.max())
        assert out.max() == pytest.approx(5 * 10)
        # the rising edge is at the same position, within one decimated step
        rise0 = np.argmax(out0[0] > 0)
        rise = np.argmax(out[0] > 0)
        assert abs(rise - rise0) <= 5 * 2**filter_range


def make_exp_pulses(baseline, M=2000, start=1000, amplitude=500, decay_ns=500):
    """Synthetic raw traces (2 ns samples) with an exponential pulse at `start`."""
    n = np.arange(M)
    pulse = np.where(
        n >= start, amplitude * np.exp(-(n - start) * 2 / decay_ns), 0
    ).round()
    return np.array([baseline + pulse, baseline + 2 * pulse]).astype(np.int64)


class TestComputeFastTriggerValidation:
    L, G = 10, 5  # FPGA cycles
    start = 1000  # pulse start in 2 ns samples = FPGA cycle 200

    def run(self, traces, **kwargs):
        return pixie16.analyze.compute_fast_trigger_validation(
            traces, L=self.L, G=self.G, threshold=100, **kwargs
        )

    def test_trigger_indices_fpga(self):
        result = self.run(make_exp_pulses(100))
        assert result["validation_passed"]
        loss = (2 * self.L + self.G - 1) * 5
        for raw, fpga in zip(result["trigger_indices"], result["trigger_indices_fpga"]):
            assert np.array_equal(fpga, (raw + loss) // 5)
            # trigger within a few FPGA cycles of the pulse start
            assert self.start // 5 <= fpga[0] <= self.start // 5 + 3

    def test_baseline_index_before_pulse(self):
        """baseline_index is in FPGA cycles and ends before the pulse."""
        result = self.run(make_exp_pulses(100))
        baseline_index = result["baseline_stats"]["baseline_index"]
        assert self.start // 5 - 5 <= baseline_index < self.start // 5
        traces_fpga = pixie16.analyze.convert_trace_to_FPGA(make_exp_pulses(100))
        # the baseline window only contains baseline
        assert np.all(traces_fpga[:, :baseline_index] == 5 * 100)

    def test_no_trigger_fallback(self):
        """Without a trigger, the first 20% of the trace (in FPGA cycles) is used."""
        traces = make_exp_pulses(100, amplitude=0)
        result = self.run(traces)
        assert all(len(t) == 0 for t in result["trigger_indices"])
        assert result["baseline_stats"]["baseline_index"] == int(2000 // 5 * 0.2)

    def test_warning_uses_rich_markup(self, capsys):
        self.run(make_exp_pulses(100, amplitude=0))
        out = capsys.readouterr().out
        assert "WARNING" in out
        assert "[orange3]" not in out

    def test_energy_independent_of_baseline(self):
        """Energies must not change when a constant baseline is added."""
        energies = []
        for baseline in [0, 100]:
            traces = make_exp_pulses(baseline)
            fast = self.run(traces)
            energy = pixie16.analyze.compute_energy_filter(
                pixie16.analyze.convert_trace_to_FPGA(traces),
                R=1,
                L=20,
                G=10,
                P=25,
                decay_ns=500,
                trigger_indices=fast["trigger_indices_fpga"],
                baseline_index=fast["baseline_stats"]["baseline_index"],
            )
            energies.append(energy["energy_values"])
        assert np.all(energies[0] > 0)
        assert energies[1] == pytest.approx(energies[0])
        # second pulse has twice the amplitude
        assert energies[0][1] == pytest.approx(2 * energies[0][0], rel=1e-3)


class TestComputeEnergyLinearity:
    def test_no_triggers(self):
        traces_fpga = pixie16.analyze.convert_trace_to_FPGA(make_exp_pulses(100))
        result = pixie16.analyze.compute_energy_linearity(
            traces_fpga,
            trigger_indices=[np.array([], dtype=int)] * 2,
            energy_values=np.zeros(2),
            baseline_index=100,
            integration_length=20,
        )
        assert not result["validation_passed"]


class TestConvertTraceToFPGA:
    def test_group_of_1D(self):
        N = 100
        input = np.arange(N)
        for filter_range, groupsize in enumerate([5, 10, 20]):
            out = pixie16.analyze.convert_trace_to_FPGA(
                input, filter_range=filter_range
            )
            result = calculate_groups(N, groupsize)
            assert np.array_equal(out, result)

    def test_group_of_2D(self):
        M = 100
        N = 20
        input_1D = np.arange(M)
        input = np.array([input_1D for i in range(N)])
        for filter_range, groupsize in enumerate([5, 10, 20]):
            out = pixie16.analyze.convert_trace_to_FPGA(
                input, filter_range=filter_range
            )
            result_1D = calculate_groups(M, groupsize)
            result = np.array([result_1D for i in range(N)])
            assert np.array_equal(out, result)

    def test_wrong_length(self):
        with pytest.raises(ValueError) as execinfo:
            N = 99
            input = np.arange(N)
            out = pixie16.analyze.convert_trace_to_FPGA(input)
        with pytest.raises(ValueError) as execinfo:
            M = 99
            N = 20
            input_1D = np.arange(M)
            input = np.array([input_1D for i in range(N)])
            out = pixie16.analyze.convert_trace_to_FPGA(input)
        with pytest.raises(ValueError) as execinfo:
            N = 90
            input = np.arange(N)
            out = pixie16.analyze.convert_trace_to_FPGA(input, filter_range=2)

    def test_wrong_filter_range(self):
        with pytest.raises(ValueError) as execinfo:
            N = 100
            input = np.arange(N)
            out = pixie16.analyze.convert_trace_to_FPGA(input, filter_range=-1)
