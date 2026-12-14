"""The filters of the Pixie-16 for single events of the binary browser.

This module does not need Qt. `ChannelFilters` holds the filter settings
of one channel in the units of the settings file (FPGA cycles and
decimated steps), `filters_from_settings` reads them from a settings
file, and `analyze_event` calculates the fast filter, the CFD and the
energy filter of a trace, aligned with it sample by sample (2 ns), as
well as the values that the Pixie-16 reports for the event.

What the analysis reproduces was checked on list-mode data of a 500 MHz
module (SlowFilterRange 1):

- the fast trigger (CFD off) is in the FPGA cycle TraceDelay - 7 of the
  trace (`pixie16.analyze.expected_trigger_index`)
- the CFD zero crossing is at the sample expected_trigger_index(...,
  cfd=True) + CFD_fraction/2
- the energy filter is sampled where its leading sum (S3) ends in the
  FPGA cycle fast trigger + (PeakSample + 1) * 2**SlowFilterRange, also
  with the CFD on (the energy uses the fast trigger, not the CFD
  trigger). The decimated clock is not aligned with the trace, so the
  decimated points can start in any of the 2**SlowFilterRange FPGA
  cycles; the sums the Pixie-16 reports (Esum_trailing, Esum_gap,
  Esum_leading) were equal to our sums for one of these phases.
"""

from dataclasses import dataclass, field, fields, replace

import numpy as np

from ...analyze import (
    CFD_PARAMETERS_500MHZ,
    calculate_CFD,
    calculate_filter,
    compute_energy_filter,
    convert_trace_to_FPGA,
    expected_trigger_index,
    get_fast_trigger_index,
)
from ..filter_settings import (
    CFDTHRESH_MAX,
    CFDTHRESH_MIN,
    FAST_THRESHOLD_MAX,
    FASTFILTER_MAX_LEN,
    FASTLENGTH_MIN_LEN,
    SLOWFILTER_MAX_LEN,
    SLOWGAP_MIN_LEN,
    SLOWLENGTH_MIN_LEN,
    _module_config,
    settings_to_channel_parameters,
)

# ChanCSRa bits: the fast trigger comes from outside (FTRIGSEL) and the
# CFD trigger is used (CFDMODE)
CSRA_FTRIGSEL_BIT = 0
CSRA_CFD_BIT = 10

# samples (2 ns) per FPGA cycle of the 500 MHz modules
ADC_CLK_DIV = 5

# SlowFilterRange of XIA's SDK (SLOWFILTERRANGE_MIN/MAX in defs.hpp)
SLOW_FILTER_RANGE_MIN = 1
SLOW_FILTER_RANGE_MAX = 6


@dataclass
class ChannelFilters:
    """Filter settings of one channel, in the units of the settings file.

    The fast filter lengths are in FPGA cycles (FastFilterRange is
    always 0), the energy filter lengths in decimated steps of
    2**slow_filter_range FPGA cycles, as SlowLength, SlowGap and
    PeakSample in a settings file. The trigger threshold is
    TRIGGER_THRESHOLD of the SDK (ADC units): FastThresh =
    TRIGGER_THRESHOLD * FastLength * 5.
    """

    fast_length: int = 10
    fast_gap: int = 10
    trigger_threshold: float = 20.0
    slow_length: int = 25
    slow_gap: int = 3
    slow_filter_range: int = 1
    peak_sample: int = 25
    tau: float = 0.1  # µs
    cfd: bool = False
    cfd_threshold: int = 120
    cfd_w: float = CFD_PARAMETERS_500MHZ["w"]
    cfd_B: int = CFD_PARAMETERS_500MHZ["B"]
    cfd_D: int = CFD_PARAMETERS_500MHZ["D"]
    cfd_L: int = CFD_PARAMETERS_500MHZ["L"]
    trace_delay: int = 50  # FPGA cycles
    # FTRIGSEL: the traces are aligned to an external fast trigger, so
    # the Pixie-16 did not trigger on the trace
    external_trigger: bool = False

    @property
    def fast_filter_threshold(self) -> float:
        """Threshold for `calculate_filter`: FastThresh / FastLength."""
        return ADC_CLK_DIV * self.trigger_threshold

    def copy(self, **changes) -> "ChannelFilters":
        return replace(self, **changes)

    def validated(self) -> "ChannelFilters":
        """A copy with the values limited as XIA's SDK does."""
        f = self.copy()
        f.fast_length = int(
            np.clip(f.fast_length, FASTLENGTH_MIN_LEN, FASTFILTER_MAX_LEN - 1)
        )
        # pypixie16's filters need a gap of at least one FPGA cycle
        f.fast_gap = int(np.clip(f.fast_gap, 1, FASTFILTER_MAX_LEN - f.fast_length))
        f.slow_filter_range = int(
            np.clip(f.slow_filter_range, SLOW_FILTER_RANGE_MIN, SLOW_FILTER_RANGE_MAX)
        )
        f.slow_length = int(
            np.clip(f.slow_length, SLOWLENGTH_MIN_LEN, SLOWFILTER_MAX_LEN - 3)
        )
        f.slow_gap = int(
            np.clip(f.slow_gap, SLOWGAP_MIN_LEN, SLOWFILTER_MAX_LEN - f.slow_length)
        )
        f.trigger_threshold = float(
            np.clip(
                f.trigger_threshold,
                0,
                (FAST_THRESHOLD_MAX - 1) / (f.fast_length * ADC_CLK_DIV),
            )
        )
        f.cfd_threshold = int(np.clip(f.cfd_threshold, CFDTHRESH_MIN, CFDTHRESH_MAX))
        return f


FILTER_FIELDS = [f.name for f in fields(ChannelFilters)]


def filters_from_settings(settings, cfd_w: float | None = None) -> list[ChannelFilters]:
    """The filter settings of each channel of a module.

    Parameters
    ----------
    settings
        A settings object of `pixie16.read.load_settings` (from a .set or
        a JSON file)
    cfd_w
        The CFD weight of the firmware. The settings do not contain it;
        by default it comes from the config file
        (`pixie16.config.cfd_weight`, 1 for XIA's firmware).

    Returns
    -------
    list[ChannelFilters]
        One entry per channel
    """
    module_data = settings.data_raw
    channels = settings_to_channel_parameters(module_data)
    ch_in = module_data["channel"]["input"]
    fpga_mhz = _module_config(module_data)["fpga_clk_mhz"]
    mod_in = module_data.get("module", {}).get("input", {})
    ffr = 2 ** int(mod_in.get("FastFilterRange", 0))

    def raw(name, ch, default):
        values = ch_in.get(name)
        if isinstance(values, list) and ch < len(values):
            return values[ch]
        return default

    if cfd_w is None:
        from pixie16.config import cfd_weight

        cfd_w = cfd_weight()

    result = []
    for ch, params in enumerate(channels):
        d = ChannelFilters()
        trace_delay = params.get("TRACE_DELAY")
        csra = int(params.get("CHANNEL_CSRA", 0))
        result.append(
            ChannelFilters(
                fast_length=int(raw("FastLength", ch, d.fast_length)),
                fast_gap=int(raw("FastGap", ch, d.fast_gap)),
                trigger_threshold=float(
                    params.get("TRIGGER_THRESHOLD", d.trigger_threshold)
                ),
                slow_length=int(raw("SlowLength", ch, d.slow_length)),
                slow_gap=int(raw("SlowGap", ch, d.slow_gap)),
                slow_filter_range=int(
                    params.get("SLOW_FILTER_RANGE", d.slow_filter_range)
                ),
                peak_sample=int(params.get("PEAK_SAMPLE", d.peak_sample)),
                tau=float(params.get("TAU", d.tau)),
                cfd=bool(csra >> CSRA_CFD_BIT & 1),
                external_trigger=bool(csra >> CSRA_FTRIGSEL_BIT & 1),
                cfd_threshold=int(raw("CFDThresh", ch, d.cfd_threshold)),
                cfd_w=cfd_w,
                trace_delay=(
                    int(round(trace_delay * fpga_mhz / ffr))
                    if trace_delay is not None
                    else d.trace_delay
                ),
            )
        )
    return result


def module_from_filename(filename) -> int:
    """Module number of a list-mode file named ...-mod<N>.bin (else 0)."""
    stem = str(filename).rsplit("/", 1)[-1].rsplit(".", 1)[0]
    head, sep, number = stem.rpartition("-mod")
    if sep and number.isdigit():
        return int(number)
    return 0


def settings_file_for(filename):
    """The settings file saved next to a list-mode file, None if there is none.

    The Pixie-16 GUIs of pypixie16 and ROOTS save `<name>.json` (older
    versions `<name>.set`) next to `<name>-mod<N>.bin`, and also
    `<name>.bin` next to `<name>.set`. Newer ROOTS versions save
    `<run>-binary-<time>[-<label>]-mod<N>.bin` next to
    `<run>-settings-<time>[-<label>].json` (or `...-<kind>.json`).
    """
    from pathlib import Path

    path = Path(filename)
    stem = path.stem
    head, sep, number = stem.rpartition("-mod")
    stems = [stem]
    if sep and number.isdigit():
        stems.insert(0, head)
    for s in stems:
        for suffix in (".json", ".set"):
            candidate = path.with_name(s + suffix)
            if candidate.is_file():
                return candidate
    for s in stems:
        if "-binary-" not in s:
            continue
        settings = s.replace("-binary-", "-settings-")
        for suffix in (".json", ".set"):
            candidate = path.with_name(settings + suffix)
            if candidate.is_file():
                return candidate
            candidates = sorted(path.parent.glob(f"{settings}-*{suffix}"))
            if candidates:
                return candidates[0]
    return None


def energy_sums(trace_fpga, slow_filter_range, L, G, end_cycle):
    """The trailing, gap and leading sums of the energy filter.

    Parameters
    ----------
    trace_fpga : np.ndarray
        1D trace in FPGA cycles (`convert_trace_to_FPGA`)
    slow_filter_range : int
        SlowFilterRange R; the filter runs on points that are the sum of
        2**R FPGA cycles
    L, G : int
        SlowLength and SlowGap in decimated points
    end_cycle : int
        FPGA cycle in the decimated point where the leading sum ends

    Returns
    -------
    np.ndarray
        Shape (2**R, 3): for each phase p of the decimated clock (the
        decimated points start in the FPGA cycles p + n*2**R) the
        trailing (S1), gap (S2) and leading (S3) sum. NaN where the sums
        need points outside of the trace.
    """
    trace = np.asarray(trace_fpga, dtype=np.int64)
    d = 2 ** int(slow_filter_range)
    cumulative = np.concatenate([[0], np.cumsum(trace)])
    out = np.full((d, 3), np.nan)
    for p in range(d):
        last = (end_cycle - p) // d  # decimated point where S3 ends
        stop = p + (last + 1) * d  # first FPGA cycle after S3
        bounds = [stop - (2 * L + G) * d, stop - (L + G) * d, stop - L * d, stop]
        if bounds[0] < 0 or stop > len(trace):
            continue
        out[p] = [cumulative[b] - cumulative[a] for a, b in zip(bounds, bounds[1:])]
    return out


@dataclass
class EventAnalysis:
    """Filters of one trace, aligned with it (one value per 2 ns sample)."""

    trace: np.ndarray
    fast_filter: np.ndarray
    fast_threshold: float
    fast_trigger: int | None  # first sample of the fast trigger
    cfd: np.ndarray | None
    cfd_zero: float | None  # sample of the CFD zero crossing
    energy_filter: np.ndarray
    energy_point: int | None  # sample where the energy is taken
    energy: float | None
    sums: np.ndarray | None  # see energy_sums
    hardware: dict = field(default_factory=dict)
    phase: int | None = None  # phase of the decimated clock that matches

    @property
    def fast_trigger_cycle(self):
        if self.fast_trigger is None:
            return None
        return self.fast_trigger // ADC_CLK_DIV

    @property
    def cfd_cycle_fraction(self):
        """FPGA cycle and CFD fraction (ns) of the CFD zero crossing."""
        return cycle_fraction(self.cfd_zero)


def cycle_fraction(zero):
    """FPGA cycle and fraction (ns) as the Pixie-16 reports a CFD time.

    A zero crossing at sample z of the trace is in the FPGA cycle c =
    floor(z/5) of the trace, with CFD_fraction = 2*(z - 5c) ns.
    """
    if zero is None:
        return None
    c = int(np.floor(zero / ADC_CLK_DIV))
    return c, 2 * (zero - ADC_CLK_DIV * c)


def hardware_values(event: dict, filters: ChannelFilters) -> dict:
    """What the Pixie-16 reported for an event, on the trace's time axis.

    Parameters
    ----------
    event
        A row of `pixie16.read.read_list_mode_data` (as a dict)
    filters
        The settings the data was taken with

    Returns
    -------
    dict
        ``energy``; ``fast_trigger`` (sample, CFD off only),
        ``cfd_zero`` (sample, CFD on and no CFD error) and ``sums``
        (S1, S2, S3) where the data has them. Without the trigger
        positions if the channel used an external fast trigger
        (FTRIGSEL).
    """
    hw = {}
    if event.get("energy") is not None:
        hw["energy"] = float(event["energy"])
    if filters.external_trigger:
        # the trace is aligned to a trigger that is not in the trace
        pass
    elif filters.cfd:
        fraction = event.get("CFD_fraction")
        if fraction is not None and not event.get("CFD_error"):
            start = expected_trigger_index(
                filters.trace_delay,
                cfd=True,
                fast_length=filters.fast_length,
                fast_gap=filters.fast_gap,
            )
            hw["cfd_zero"] = start + float(fraction) / 2
    else:
        hw["fast_trigger"] = expected_trigger_index(filters.trace_delay)
    names = ("Esum_trailing", "Esum_gap", "Esum_leading")
    if all(event.get(n) is not None for n in names):
        values = [event[n] for n in names]
        if not any(isinstance(v, float) and np.isnan(v) for v in values):
            hw["sums"] = np.array(values, dtype=float)
    return hw


def analyze_event(trace, filters: ChannelFilters, event: dict | None = None):
    """Calculate the filters of the Pixie-16 for one trace.

    Parameters
    ----------
    trace : np.ndarray
        Raw trace (2 ns samples); it is cropped to whole FPGA cycles
    filters : ChannelFilters
        The settings to use
    event : dict, optional
        The list-mode data of the event, to add the values the Pixie-16
        reported (`hardware_values`)

    Returns
    -------
    EventAnalysis
    """
    f = filters
    trace = np.asarray(trace)
    trace = trace[: len(trace) // ADC_CLK_DIV * ADC_CLK_DIV].astype(np.int64)
    M = len(trace)
    nan = np.full(M, np.nan)

    fast_threshold = f.fast_filter_threshold
    Lf, Gf = f.fast_length / 100, f.fast_gap / 100
    fast_filter = nan
    fast_trigger = None
    if M >= ADC_CLK_DIV * (2 * f.fast_length + f.fast_gap):
        fast_filter = np.ravel(calculate_filter(trace, L=Lf, G=Gf))
        triggers = get_fast_trigger_index(fast_filter[np.newaxis, :], fast_threshold)[0]
        if len(triggers):
            fast_trigger = int(triggers[0])

    cfd = None
    cfd_zero = None
    if f.cfd:
        cfd, zero, _, _ = calculate_CFD(
            trace,
            t=np.arange(M, dtype=float),
            CFD_threshold=f.cfd_threshold,
            FF_threshold=fast_threshold,
            Lf=Lf,
            Gf=Gf,
            w=f.cfd_w,
            B=f.cfd_B,
            D=f.cfd_D,
            L=f.cfd_L,
        )
        cfd = np.ravel(cfd)
        zero = np.atleast_1d(zero)[0]
        if zero is not None and np.isfinite(zero):
            cfd_zero = float(zero)

    fpga = convert_trace_to_FPGA(trace[np.newaxis, :])
    d = 2**f.slow_filter_range
    trigger_cycles = [] if fast_trigger is None else [fast_trigger // ADC_CLK_DIV]
    baseline_index = max(1, (trigger_cycles or [10])[0] - f.fast_length - f.fast_gap)
    energy = compute_energy_filter(
        fpga,
        R=f.slow_filter_range,
        L=f.slow_length,
        G=f.slow_gap,
        P=f.peak_sample,
        decay_ns=f.tau * 1000,
        trigger_indices=[np.array(trigger_cycles, dtype=int)],
        baseline_index=baseline_index,
    )
    energy_filter = np.repeat(energy["energy_traces"][0]["result"], ADC_CLK_DIV)

    energy_point = None
    energy_value = None
    sums = None
    if fast_trigger is not None:
        end_cycle = fast_trigger // ADC_CLK_DIV + (f.peak_sample + 1) * d
        energy_point = end_cycle * ADC_CLK_DIV
        if energy_point >= M:
            energy_point = None
        sums = energy_sums(
            fpga[0], f.slow_filter_range, f.slow_length, f.slow_gap, end_cycle
        )

    hardware = hardware_values(event, f) if event is not None else {}
    phase = None
    if sums is not None and "sums" in hardware:
        for p, s in enumerate(sums):
            if np.array_equal(s, hardware["sums"]):
                phase = p
                break
    if sums is not None:
        # the energy from the sums of the phase that the Pixie-16 used
        # (phase 0, which `compute_energy_filter` uses, if unknown) and the
        # baseline of the trace before the trigger
        S1, S2, S3 = sums[phase if phase is not None else 0]
        if np.isfinite([S1, S2, S3]).all():
            c = energy["coefficients"]
            energy_value = float(
                4 * (-c["c1"] * S1 + c["c2"] * S2 + c["c3"] * S3) - energy["baseline"]
            )

    return EventAnalysis(
        trace=trace,
        fast_filter=fast_filter,
        fast_threshold=fast_threshold,
        fast_trigger=fast_trigger,
        cfd=cfd,
        cfd_zero=cfd_zero,
        energy_filter=energy_filter,
        energy_point=energy_point,
        energy=energy_value,
        sums=sums,
        hardware=hardware,
        phase=phase,
    )
