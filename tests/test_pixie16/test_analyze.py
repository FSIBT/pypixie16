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

    def test_threshold_reached(self):
        """A sample equal to the threshold triggers, as in calculate_CFD."""
        trace = np.array([0, 0, 3, 5, 0, 3, 3, 0])
        out = pixie16.analyze.get_fast_trigger_index(trace, threshold=3)
        assert np.array_equal(out, [2, 5])


class TestCalculateCFD:
    def test_1D_matches_2D(self):
        traces = make_step_traces(N=1)
        kwargs = dict(CFD_threshold=10, FF_threshold=10, Lf=0.1, Gf=0.1)
        CFD2, cfdtime2, FF2, IDXerr2 = pixie16.analyze.calculate_CFD(traces, **kwargs)
        CFD1, cfdtime1, FF1, IDXerr1 = pixie16.analyze.calculate_CFD(
            traces[0], **kwargs
        )
        assert np.array_equal(CFD1, CFD2[0], equal_nan=True)
        assert np.array_equal(FF1, FF2[0], equal_nan=True)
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
        # same length as the input, the first (2L+G-1) FPGA cycles are NaN
        loss = (2 * L + G - 1) * 5
        assert out.shape == (2, 500)
        assert np.all(np.isnan(out[:, :loss]))
        assert not np.any(np.isnan(out[:, loss:]))
        # baseline region: 0
        assert np.all(out[:, loss:200] == 0)
        # maximum: full step in the leading sum and none in the trailing sum
        assert np.nanmax(out) == pytest.approx(5 * 10)

    def test_1D(self):
        traces = make_step_traces(N=1)
        out2 = pixie16.analyze.calculate_filter(traces, L=0.1, G=0.05)
        out1 = pixie16.analyze.calculate_filter(traces[0], L=0.1, G=0.05)
        assert np.array_equal(out1, out2[0], equal_nan=True)

    @pytest.mark.parametrize("L", [0.29, 0.57, 0.07])
    def test_rounding(self, L):
        """L in us is rounded (not truncated) to FPGA cycles."""
        traces = make_step_traces(N=1, M=1000)
        out = pixie16.analyze.calculate_filter(traces, L=L, G=0.02)
        Lc = round(L * 100)
        assert out.shape[1] == 1000
        assert np.isnan(out[0]).sum() == (2 * Lc + 2 - 1) * 5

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
        # the first (2L+G-1) decimated steps are NaN
        d = 2**filter_range
        assert out.shape[1] == 1000
        assert np.isnan(out[0]).sum() == (48 // d - 1) * 5 * d
        # same plateau height
        assert np.nanmax(out) == pytest.approx(np.nanmax(out0))
        assert np.nanmax(out) == pytest.approx(5 * 10)
        # the rising edge is at the step, within one decimated step
        rise0 = np.argmax(out0[0] > 0)
        rise = np.argmax(out[0] > 0)
        assert rise0 == 400
        assert 400 <= rise < 400 + 5 * d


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
        for raw, fpga in zip(result["trigger_indices"], result["trigger_indices_fpga"]):
            assert np.array_equal(fpga, raw // 5)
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


class TestAlignment:
    """All trace-like outputs have the length of the input and are aligned with it.

    The references below calculate each output point directly from the
    equations in the manual (eq. 3-1 and 3-5), at the input sample that
    it belongs to.
    """

    M = 500  # 1 us of 2 ns samples
    trace_delay = 40  # 0.4 us in FPGA cycles
    start = 5 * trace_delay  # pulse at the trigger position

    def traces(self):
        rng = np.random.default_rng(0)
        n = np.arange(self.M)
        pulse = np.where(n >= self.start, 800 * np.exp(-(n - self.start) / 100), 0)
        return (100 + pulse + rng.normal(0, 2, (3, self.M))).round().astype(np.int64)

    @pytest.mark.parametrize("filter_range", [0, 1, 2])
    @pytest.mark.parametrize("L, G", [(2, 2), (10, 5), (4, 1)])
    def test_filter_matches_equation(self, L, G, filter_range):
        """Eq. 3-1 on the decimated trace, at the last sample that it uses."""
        traces = self.traces()
        d = 2**filter_range
        out = pixie16.analyze.calculate_filter(
            traces, L=L * d * 0.01, G=G * d * 0.01, filter_range=filter_range
        )
        assert out.shape == traces.shape
        group = 5 * d
        decimated = traces.reshape(len(traces), -1, group).sum(axis=2)
        for i in range(self.M):
            k = i // group  # decimated point of sample i
            if k < 2 * L + G - 1:
                assert np.all(np.isnan(out[:, i]))
                continue
            lead = decimated[:, k - L + 1 : k + 1].sum(axis=1)
            trail = decimated[:, k - 2 * L - G + 1 : k - L - G + 1].sum(axis=1)
            assert out[:, i] == pytest.approx((lead - trail) / (L * d))

    @pytest.mark.parametrize("w, B, D, L", [(1, 5, 5, 1), (0.5, 3, 4, 2)])
    def test_CFD_matches_equation(self, w, B, D, L):
        """Eq. 3-5 at position k uses the samples from k-B-D to k+L.

        It is placed at k+L, the last sample it uses.
        """
        traces = self.traces()
        CFD, _, FF, _ = pixie16.analyze.calculate_CFD(traces, w=w, B=B, D=D, L=L)
        assert CFD.shape == FF.shape == traces.shape

        def S(k):
            return traces[:, k : k + L + 1].sum(axis=1)

        for p in range(self.M):
            if p < B + D + L:
                assert np.all(np.isnan(CFD[:, p]))
                continue
            k = p - L
            # w = 1/2 is one shift on the FPGA, which rounds down
            weighted = np.floor(w * (S(k) - S(k - B)))
            expected = weighted - (S(k - D) - S(k - D - B))
            assert CFD[:, p] == pytest.approx(expected)

    def test_CFD_time_near_pulse(self):
        """The CFD zero crossing is a few samples after the start of the pulse."""
        traces = self.traces()
        _, cfdtime, _, IDXerr = pixie16.analyze.calculate_CFD(
            traces, CFD_threshold=100, FF_threshold=100, Lf=0.02, Gf=0.02
        )
        assert IDXerr == []
        for t in cfdtime:
            # in ns, the CFD crosses zero B=5 samples after the edge
            assert 2 * self.start <= t <= 2 * (self.start + 10)

    def test_fast_trigger_at_pulse(self):
        """The fast trigger is in the FPGA cycles just after the start of the pulse."""
        traces = self.traces()
        result = pixie16.analyze.compute_fast_trigger_validation(
            traces, L=2, G=2, threshold=100
        )
        assert result["fast_triggers"].shape == traces.shape
        for raw, fpga in zip(result["trigger_indices"], result["trigger_indices_fpga"]):
            assert self.start <= raw[0] < self.start + 2 * 5
            assert fpga[0] == raw[0] // 5
            # the filter crosses the threshold at that sample
            assert result["fast_triggers"][0][raw[0] - 1] < 100

    def test_expected_trigger_index(self):
        # TraceDelay 0.4 us = 40 FPGA cycles in a 1 us trace
        latency = pixie16.analyze.FAST_TRIGGER_LATENCY
        assert pixie16.analyze.expected_trigger_index(40) == 5 * (40 - latency)
        # with CFD on, the trigger moves with FastLength + FastGap
        offset = pixie16.analyze.CFD_TRIGGER_OFFSET
        for L, G in [(2, 2), (10, 10), (4, 1)]:
            index = pixie16.analyze.expected_trigger_index(
                40, cfd=True, fast_length=L, fast_gap=G
            )
            assert index == 5 * (40 + L + G + offset)
        with pytest.raises(ValueError):
            pixie16.analyze.expected_trigger_index(40, cfd=True)

    @pytest.mark.parametrize(
        "R, offset", [(0, 2), (1, 3), (2, 2), (3, 2), (4, 1), (5, 0), (6, 1)]
    )
    def test_default_peak_sample(self, R, offset):
        # values of XIA's PixieSDK (channel.cpp)
        assert pixie16.analyze.default_peak_sample(17, R) == 17 - offset

    def test_CFD_search_armed_by_fast_trigger(self):
        """A zero crossing before the fast trigger is not used."""
        traces = self.traces()
        early = traces.copy()
        # a small bump long before the pulse: the CFD crosses zero there,
        # but the fast filter stays below threshold
        early[:, 20:22] += 30
        CFD, cfdtime, _, IDXerr = pixie16.analyze.calculate_CFD(
            early, CFD_threshold=10, FF_threshold=100, Lf=0.02, Gf=0.02
        )
        assert IDXerr == []
        assert np.any((CFD[0, 20:40][:-1] >= 0) & (CFD[0, 20:40][1:] < 0))
        _, reference, _, _ = pixie16.analyze.calculate_CFD(
            traces, CFD_threshold=10, FF_threshold=100, Lf=0.02, Gf=0.02
        )
        assert cfdtime == pytest.approx(reference)

    def test_CFD_FF_delay_none_is_default(self):
        traces = self.traces()
        kwargs = dict(CFD_threshold=100, FF_threshold=100, Lf=0.02, Gf=0.02)
        _, default, _, _ = pixie16.analyze.calculate_CFD(traces, **kwargs)
        _, none, _, _ = pixie16.analyze.calculate_CFD(traces, FF_delay=None, **kwargs)
        assert none == pytest.approx(default)

    @pytest.mark.parametrize("R", [0, 1, 2])
    @pytest.mark.parametrize("L, G, P", [(5, 3, 4), (20, 10, 15), (40, 20, 30)])
    def test_energy_filter_matches_sums(self, R, L, G, P):
        """The energy filter and the three sums are causal, in FPGA cycles."""
        traces_fpga = pixie16.analyze.convert_trace_to_FPGA(self.traces())
        d = 2**R
        trigger = self.start // 5
        energy = pixie16.analyze.compute_energy_filter(
            traces_fpga,
            R=R,
            L=L,
            G=G,
            P=P,
            decay_ns=200,
            trigger_indices=[np.array([trigger])] * 3,
            baseline_index=trigger - 2,
        )
        sums = pixie16.analyze.compute_three_sums(traces_fpga, R, L, G)
        c = energy["coefficients"]
        decimated = traces_fpga.reshape(3, -1, d).sum(axis=2)
        pad = 0
        n = decimated.shape[1]
        if n - 2 * L - G + 1 <= 0:
            pad = 2 * (L + G)
        elif n - 2 * L - G + 1 <= 20:
            pad = L + G
        for i, (e, s) in enumerate(
            zip(energy["energy_traces"], sums["three_sums_results"])
        ):
            result = e["result"]
            assert len(result) == traces_fpga.shape[1]
            for name in ["S1", "S2", "S3"]:
                assert len(s[name]) == traces_fpga.shape[1]
            for j in range(traces_fpga.shape[1]):
                k = j // d  # decimated point
                if k < 2 * L + G - 1 - pad or k >= n:
                    assert np.isnan(result[j])
                    assert np.isnan(s["S3"][j])
                    continue
                if pad or k < 2 * L + G - 1:
                    # calculated with the baseline padding
                    continue
                S1 = decimated[i, k - 2 * L - G + 1 : k - L - G + 1].sum()
                S2 = decimated[i, k - L - G + 1 : k - L + 1].sum()
                S3 = decimated[i, k - L + 1 : k + 1].sum()
                assert (s["S1"][j], s["S2"][j], s["S3"][j]) == (S1, S2, S3)
                expected = 4 * (-c["c1"] * S1 + c["c2"] * S2 + c["c3"] * S3)
                assert result[j] == pytest.approx(expected - energy["baseline"])
            # the energy is sampled P+1 energy steps after the trigger
            assert e["trigger_pos"] == (trigger // d + P + 1) * d
            if e["trigger_pos"] < len(result):
                assert energy["energy_values"][i] == result[e["trigger_pos"]]


@pytest.mark.parametrize(
    "w, expected",
    [
        # as the FPGA: shifts that round down, also for negative values
        (5 / 16, lambda x: x // 4 + x // 16),
        (1, lambda x: x),
        (2.5, lambda x: 2 * x + x // 2),
        # not a binary fraction: floating point
        (0.3, lambda x: 0.3 * x),
    ],
)
def test_cfd_weight(w, expected):
    from pixie16.analyze import _cfd_weight

    x = np.arange(-100, 101, dtype=np.int64)
    np.testing.assert_array_equal(_cfd_weight(x, w), expected(x))


def test_calculate_CFD_weight_rounds_down():
    """w = 5/16 rounds each shift down, which moves the zero crossing."""
    trace = np.full(100, 100, dtype=np.int64)
    trace[50:] += np.array([3, 17, 40, 41, 37, 30, 22, 15, 9, 5] * 5)
    cfd_shift, *_ = pixie16.analyze.calculate_CFD(trace, w=5 / 16)
    cfd_float, *_ = pixie16.analyze.calculate_CFD(trace, w=0.3125000001)
    valid = ~np.isnan(cfd_shift)
    # two shifts each round down by less than 1
    difference = cfd_float[valid] - cfd_shift[valid]
    assert np.all((difference > -1e-6) & (difference < 2))
    assert difference.max() > 0.1
