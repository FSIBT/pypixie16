"""Analysis functions for PIXIE-16 nuclear physics data.

This module provides functions for processing and analyzing data from PIXIE-16
digital signal processing modules, including trace analysis, filter calculations,
and timing measurements. All functions support both single traces (1D arrays)
and multiple traces (2D arrays) through automatic dimension handling.

Key Features
------------
- Trace preprocessing and FPGA simulation
- CFD (Constant Fraction Discriminator) calculations
- Trapezoidal filter implementations
- Trigger detection and timing analysis
- Automatic 1D/2D array handling via decorators

Typical Usage
-------------
>>> import pixie16.analyze as analyze
>>> filtered_traces = analyze.calculate_filter(raw_traces, L=0.5, G=0.1)
>>> CFD, cfdtime, fast_filter, IDXerr = analyze.calculate_CFD(
...     traces, Lf=0.02, Gf=0.02
... )

Alignment of the outputs
------------------------
Every trace-like output has the same length as its input trace and is
aligned with it sample by sample, so it can be plotted on the same
x-axis as the trace. Points that cannot be calculated from the trace
are NaN.

The filters on the Pixie-16 run continuously, so we place each output
point where the FPGA calculates it (manual section 3.3.8, eq. 3-1 and
3-5):

- The trapezoidal filters (fast filter, energy filter, the energy
  sums) are causal: the output at sample i is calculated from the
  input up to sample i. The first (2L+G-1) decimated steps of the
  output are NaN, i.e. the padding is on the left.
- The CFD (eq. 3-5) at position k uses the input from k-B-D to k+L.
  It is also placed at the last input point it uses, k+L, which is
  where the Pixie-16 reports the zero crossing. The first B+D+L
  samples of the output are NaN.

Where the trigger is in a trace depends on the settings (manual,
section 4.2.3.9 "Capture Timing of List Mode Data Values", page 77): see
`expected_trigger_index`.
"""

from functools import wraps

import numpy as np
from rich import print


def ensure_2d_array(f=None, *, keep=()):
    """Decorator to handle 1D/2D array conversions for analysis functions.

    This decorator ensures that the first argument is always a 2D array for processing,
    then converts back to 1D if the input was originally 1D. This allows analysis
    functions to work consistently with both single traces and multiple traces.

    For 1D input, a returned numpy array or list (one entry per trace)
    is reduced to its first entry. A returned tuple is treated as
    several return values: each of them is reduced to its first entry,
    except for the ones whose position is listed in `keep`. Those are
    not per-trace values and are returned unchanged.

    Parameters
    ----------
    f : callable
        Function to wrap that expects 2D numpy arrays as first argument.
    keep : tuple[int], optional
        Positions in a returned tuple that should not be reduced to the
        first trace for 1D input.

    Returns
    -------
    callable
        Wrapped function that handles automatic 1D/2D conversion.

    Raises
    ------
    TypeError
        If first argument is not a numpy array.

    Examples
    --------
    >>> @ensure_2d_array
    ... def process_traces(traces):
    ...     return traces.mean(axis=1)
    """
    if f is None:
        return lambda func: ensure_2d_array(func, keep=keep)

    @wraps(f)
    def wrap(*args, **kwargs):
        # check if first argument is accessible and a numpy array
        try:
            array = args[0]
        except IndexError:
            raise TypeError(
                f"[ERROR] {f.__name__}: first argument needs to be a numpy array"
            )
        if not isinstance(array, np.ndarray):
            raise TypeError(
                f"[ERROR] {f.__name__}: first argument needs to be a numpy array"
            )

        # convert 1D to 2D if needed
        if len(array.shape) == 1:
            array = array[np.newaxis, :]
            args = list(args)
            args[0] = array
            one_dim = True
        else:
            one_dim = False

        # call orginal function now with a 2D array
        out = f(*args, **kwargs)

        # convert 2D array back to 1D if needed
        if one_dim:
            if isinstance(out, np.ndarray):
                out = out[0]
            elif isinstance(out, list):
                # one entry per trace
                out = out[0]
            elif isinstance(out, tuple):
                # several return values, each one with one entry per trace
                out = tuple(o if i in keep else o[0] for i, o in enumerate(out))
        return out

    return wrap


def _cumulative_sum(traces: np.ndarray) -> np.ndarray:
    """Cumulative sums of 2D traces, with a leading column of zeros.

    The sum of the n points of a trace that start at index j is
    ``out[:, j + n] - out[:, j]``, for every j at once. The sums are
    int64, so they are exact.
    """
    out = np.zeros((traces.shape[0], traces.shape[1] + 1), dtype=np.int64)
    np.cumsum(traces, axis=1, dtype=np.int64, out=out[:, 1:])
    return out


def _three_sums(traces: np.ndarray, L: int, G: int):
    """The trailing, gap and leading sums of a trapezoidal filter.

    For 2D traces of length M, returns three int64 arrays of shape
    (N, M - 2L - G + 1). At output position j they hold the sum of the
    L points that start at j (S1), of the next G points (S2) and of the
    L points after those (S3).
    """
    cumulative = _cumulative_sum(traces)
    m = traces.shape[1] - 2 * L - G + 1
    S1 = cumulative[:, L : L + m] - cumulative[:, :m]
    S2 = cumulative[:, L + G : L + G + m] - cumulative[:, L : L + m]
    S3 = cumulative[:, 2 * L + G : 2 * L + G + m] - cumulative[:, L + G : L + G + m]
    return S1, S2, S3


def _decimate(traces: np.ndarray, slow_filter_range: int) -> np.ndarray:
    """Sum groups of slow_filter_range points of 2D traces (int64)."""
    traces = np.asarray(traces).astype(np.int64)
    n = traces.shape[1] // slow_filter_range
    traces = traces[:, : n * slow_filter_range]
    return traces.reshape(len(traces), n, slow_filter_range).sum(axis=2)


def _pad(traces: np.ndarray, pad_length: int, value: int) -> np.ndarray:
    """Add pad_length points with the given value on both sides of 2D traces."""
    # np.pad takes about 25 us even for one short trace
    N, M = traces.shape
    out = np.full((N, M + 2 * pad_length), value, dtype=traces.dtype)
    out[:, pad_length : pad_length + M] = traces
    return out


def _align(result: np.ndarray, length: int, offset: int) -> np.ndarray:
    """Place the 2D result at column `offset` of a NaN array of the given length.

    Values that would end up outside of [0, length) are dropped.
    """
    N, M = result.shape
    out = np.full((N, length), np.nan)
    start = max(offset, 0)
    stop = min(offset + M, length)
    if stop > start:
        out[:, start:stop] = result[:, start - offset : stop - offset]
    return out


def _expand(result: np.ndarray, factor: int) -> np.ndarray:
    """Repeat each point of 2D results `factor` times (as float)."""
    result = result.astype(np.float64)
    if factor == 1:
        return result
    return np.repeat(result, factor, axis=1)


def _align_slow(results: np.ndarray, length: int, slow_filter_range: int, offset: int):
    """Align the output of a filter on decimated FPGA traces with the FPGA traces.

    `results` are calculated on FPGA traces of the given length that
    were decimated by slow_filter_range, and results[:, m] belongs to
    the decimated point m + offset. Returns float arrays of shape
    (N, length) where each decimated point covers slow_filter_range
    FPGA cycles; points that are not calculated are NaN.
    """
    n = length // slow_filter_range
    out = _expand(_align(results, n, offset), slow_filter_range)
    if out.shape[1] < length:
        out = np.concatenate(
            [out, np.full((len(out), length - out.shape[1]), np.nan)], axis=1
        )
    return out


# Measured on data from a 500 MHz module with CFD off: the fast filter
# (calculated with `calculate_filter`) crosses the threshold 7 FPGA
# cycles before the trigger position of the trace (TraceDelay),
# independent of FastLength. The difference is the latency of the
# trigger logic on the FPGA. The threshold for `calculate_filter` is
# FastThresh/FastLength (TRIGGER_THRESHOLD in ADC units), since the
# filter is normalised by L.
FAST_TRIGGER_LATENCY = 7  # FPGA cycles

# Measured on the same data with CFD on: the CFD trigger is in the FPGA
# cycle TraceDelay + FastLength + FastGap - 10 of the trace (for
# FastLength = FastGap = 2 and 10; the data cannot tell whether it
# depends on FastLength + FastGap or on 2*FastLength).
CFD_TRIGGER_OFFSET = -10  # FPGA cycles, plus FastLength + FastGap

# The CFD parameters that the firmware of the 500 MHz modules uses
# (manual Table 3-4). Custom firmware can use another weight w, see
# `pixie16.config.cfd_weight`.
CFD_PARAMETERS_500MHZ = {"w": 1, "B": 5, "D": 5, "L": 1}


def _cfd_weight(values, w):
    """Multiply integer values by the CFD weight w as the FPGA does.

    The firmware multiplies by a binary fraction with shifts, each
    rounded down: w = 5/16 gives floor(x/4) + floor(x/16). Our data of a
    firmware with w = 5/16 only agree with this, not with 5*x/16. A w
    that is not a binary fraction (only for trying values offline) is
    applied in floating point.
    """
    from fractions import Fraction

    fraction = Fraction(w).limit_denominator(2**20)
    denominator = fraction.denominator
    if fraction != w or denominator & (denominator - 1) or fraction < 0:
        return w * values
    whole, rest = divmod(fraction.numerator, denominator)
    result = whole * values
    shift = denominator.bit_length() - 1
    for bit in range(shift):
        if rest >> bit & 1:
            # arithmetic shift: rounds down, also for negative values
            result = result + (values >> (shift - bit))
    return result


def expected_trigger_index(
    trace_delay: int,
    cfd: bool = False,
    fast_length: int | None = None,
    fast_gap: int | None = None,
) -> int:
    """Sample index in a raw trace (2 ns samples) where we expect the trigger.

    A trace is captured so that the trigger that started it is TraceDelay
    FPGA cycles after the first sample (manual section 4.2.3.9, "Capture
    Timing of List Mode Data Values", page 77). Which trigger that is
    depends on the settings, and there is a latency between the trigger
    and the capture that we measured on data of a 500 MHz module:

    - CFD off: the fast trigger (ftrig_loc for local triggers). Our
      fast filter (`calculate_filter`, `compute_fast_trigger_validation`)
      crosses the threshold (FastThresh/FastLength) in the FPGA cycle
      TraceDelay - `FAST_TRIGGER_LATENCY`, for every event; this
      function returns the first sample of that cycle.
    - CFD on: the CFD trigger (cfdtrig). The zero crossing of
      `calculate_CFD` is in the FPGA cycle TraceDelay + FastLength +
      FastGap - 10 (`CFD_TRIGGER_OFFSET`), and the Pixie-16 reports
      its position in the cycle as CFD_fraction: the zero crossing is
      at the returned sample + CFD_fraction/2.

    For global or validation triggers (e.g. FTRIGSEL set in
    ChanCSRa) the trace is aligned to the external trigger instead, and
    the pulse can be anywhere in the trace.

    Parameters
    ----------
    trace_delay
        TraceDelay in FPGA cycles (PAFlength - TriggerDelay)
    cfd
        True if the CFD was enabled (ChanCSRa bit CFDMODE)
    fast_length, fast_gap
        FastLength and FastGap in FPGA cycles, needed if cfd is True

    Returns
    -------
    int
        Sample index (2 ns samples) in the raw trace
    """
    trace_delay = int(trace_delay)
    if cfd:
        if fast_length is None or fast_gap is None:
            raise ValueError("fast_length and fast_gap are needed with the CFD on")
        cycle = trace_delay + int(fast_length) + int(fast_gap) + CFD_TRIGGER_OFFSET
        return 5 * cycle
    return 5 * (trace_delay - FAST_TRIGGER_LATENCY)


@ensure_2d_array
def convert_trace_to_FPGA(traces: np.ndarray, filter_range: int = 0):
    """Convert ADC traces to FPGA clock rate representation.

    The FPGA (100 MHz = 10 ns) always handels at least 5 data points
    (2ns) at a time. It does this by adding up 5 data points into a
    single point.

    For some calculations the FPGA sums up more data points (up to
    2^filter_range), for example, for the energy calculations the minimum
    filter_range setting is 1.

    Parameters
    ----------
    traces : np.ndarray
        Trace data with 2ns time steps. Shape (N, M) for N traces of M samples.
        M must be a multiple of 5*2^filter_range to match FPGA processing.
    filter_range : int, default=0
        FPGA decimation factor. 5*2^filter_range points are summed together
        to simulate FPGA clock grouping.

    Returns
    -------
    np.ndarray
        Decimated traces with shape (N, M//(5*2^filter_range)).

    Raises
    ------
    ValueError
        If filter_range < 0 or trace length not divisible by group size.

    Notes
    -----
    The FPGA processes data at 100MHz (10ns periods) by grouping ADC samples
    taken at 500MHz (2ns periods). This function simulates that grouping.

    """
    N, M = traces.shape

    if filter_range < 0:
        raise ValueError("The filter_range parameter needs to be >= 0")

    group = 5 * 2**filter_range

    if M % group != 0:
        raise ValueError(
            f"The trace length is not a multiple of 5*2^filter_range, for filter_range={filter_range}"
        )

    return traces.reshape(N, M // group, group).sum(axis=2)


@ensure_2d_array(keep=(3,))
def calculate_CFD(
    traces,
    t=None,
    CFD_threshold=None,
    FF_threshold=None,
    Lf=0.02,
    Gf=0.02,
    w=1,
    B=5,
    D=5,
    L=1,
    Nbkgd=10,
    FF_delay=5,
    CFD_delay=0,
):
    """Calculate Constant Fraction Discriminator (CFD) traces.

    Implements the CFD algorithm used by PIXIE-16 modules for precise timing
    measurements. The CFD provides sub-sample timing resolution by finding
    zero-crossings in a processed trace signal.

    Parameters
    ----------
    traces : np.ndarray
        Input trace data, shape (N, M) for N traces of M samples.
    t : np.ndarray, optional
        Time axis for traces (one value per sample). If None, creates a
        linear time axis in nanoseconds (2 ns per sample). The CFD times
        are returned in the units of this axis.
    CFD_threshold : float, optional
        CFD threshold for zero-crossing detection. If None (default), any
        value above 0 passes.
    FF_threshold : float, optional
        Fast filter threshold: the fast trigger arms the search for the
        CFD trigger. The fast filter is normalised by its length, so use
        FastThresh/FastLength. If None (default), any value above 0
        passes.
    Lf : float, default=0.02
        Fast filter integration time in microseconds.
    Gf : float, default=0.02
        Fast filter gap time in microseconds.
    w, B, D, L : default 1, 5, 5, 1
        CFD weight, B, delay and length of eq. 3-5 (B, D and L in 2 ns
        samples). The defaults are the values the firmware of the
        500 MHz modules uses (Table 3-4, also in
        `CFD_PARAMETERS_500MHZ`); custom firmware can use another w
        (`pixie16.config.cfd_weight`). As on the FPGA, a w that is a
        binary fraction is applied with shifts that round down. Other
        values can be used to try other CFD settings offline.
    Nbkgd : int, default=10
        Number of background samples for noise checking.
    FF_delay : int, default=5
        The search for the CFD trigger starts this many samples (2 ns)
        before the start of the FPGA cycle of the fast trigger (the
        first sample where the fast filter is above FF_threshold). The
        default of one FPGA cycle reproduced the zero crossing that the
        Pixie-16 reported for about 93% of the events of our data.
        None also means the default.
    CFD_delay : int, default=0
        The search for the CFD trigger starts this many samples later.

    Returns
    -------
    CFD : np.ndarray
        CFD traces, shape (N, M), aligned with the input: eq. 3-5 of the
        manual at position k, which uses the input from k-B-D to k+L, is
        placed at the last sample it uses, CFD[k+L]. The first B+D+L
        points are NaN. 1D for 1D input.
    cfdtime : list
        Zero-crossing time for each trace (None if not found), in the
        units of `t`. A single value for 1D input.
    FF : np.ndarray
        Fast filter output used in the calculation, shape (N, M), see
        `calculate_filter`. 1D for 1D input.
    IDXerr : list
        Indices of the traces without a CFD trigger (also a list for 1D
        input: empty or ``[0]``).

    Notes
    -----
    This implementation follows the PIXIE-16 manual section 3.3.8.2 (page 47).
    The algorithm is optimized for the 500 MHz ADC version.

    The CFD is calculated from the 2 ns samples, as on the FPGA: with
    the CFD placed at k+L, the zero crossings match the CFD time that
    the Pixie-16 reports (FPGA cycle and CFD_fraction) to 0.01 samples.
    The CFD trigger is the first zero crossing (from positive to
    negative) after the search started (see FF_delay) where the CFD
    reached CFD_threshold between the start of the search and the
    crossing. The Pixie-16 reports the FPGA cycle that contains the
    first sample after the zero crossing, and the CFD_fraction (in ns,
    as decoded by pypixie16) is twice the distance of the zero crossing
    from the first sample of that cycle (in samples).
    """

    # no threshold given: accept any value above 0
    if CFD_threshold is None:
        CFD_threshold = np.nextafter(0, 1)
    if FF_threshold is None:
        FF_threshold = np.nextafter(0, 1)

    traces = traces.astype(np.int64)
    NR_traces, length = traces.shape

    if t is None:
        t = np.linspace(0, 2 * (length - 1), length)  # in ns

    # calculate the CFD, see section 3.3.8.2, page 47 of the PIXIE
    # manual: at each position k, the sums of the L+1 points that
    # start at k, k-B, k-D and k-D-B. The CFD at k uses the points from
    # k-B-D to k+L; like the other filters it is placed at the last
    # point it uses, k+L, which is also where the Pixie-16 reports the
    # zero crossing. The first B+D+L points are NaN.
    CFD = np.full((NR_traces, length), np.nan)
    first = B + D + L  # first point of the CFD
    n = length - first  # number of positions k
    if n > 0:
        cumulative = _cumulative_sum(traces)
        # sum of the L+1 points that start at each position
        S = cumulative[:, L + 1 :] - cumulative[:, : -(L + 1)]
        CFD[:, first:] = _cfd_weight(S[:, B + D : B + D + n] - S[:, D : D + n], w) - (
            S[:, B : B + n] - S[:, :n]
        )

    # Lf and Gf go into fast_filter, we now want them in microseconds!
    fast_filter = calculate_filter(traces, Lf, Gf)

    # now find the zero crossing
    low = 0
    IDXerr = []
    cfdtime = []
    delay = 5 if FF_delay is None else FF_delay
    for i, (CFDtrace, FFtrace) in enumerate(zip(CFD, fast_filter)):
        # check that the first Nbkgd points of the filters (noise) are
        # below threshold. The PIXIE should always record some noise
        # first.
        FFvalid = FFtrace[~np.isnan(FFtrace)]
        CFDvalid = CFDtrace[first:]
        if (FFvalid[:Nbkgd].size and FFvalid[:Nbkgd].max() >= FF_threshold) or (
            CFDvalid[:Nbkgd].size and CFDvalid[:Nbkgd].max() > CFD_threshold
        ):
            low += 1

        # the fast trigger (first sample where the fast filter is above
        # threshold) arms the search; it starts FF_delay samples before
        # the FPGA cycle of the fast trigger
        above = np.flatnonzero(FFtrace >= FF_threshold)
        if not len(above) or n <= 1:
            cfdtime.append(None)
            IDXerr.append(i)
            continue
        start = max(5 * (above[0] // 5) - delay + CFD_delay, first)
        search = CFDtrace[start:]
        # zero crossings from positive to negative between p and p+1
        crossings = np.flatnonzero((search[:-1] >= 0) & (search[1:] < 0))
        # the CFD has to reach the threshold after the search started
        reached = np.maximum.accumulate(search) >= CFD_threshold
        crossings = crossings[reached[crossings]]
        if not len(crossings):
            cfdtime.append(None)
            IDXerr.append(i)
            continue

        left = start + crossings[0]
        right = left + 1
        zer = t[left] + CFDtrace[left] * (t[right] - t[left]) / (
            CFDtrace[left] - CFDtrace[right]
        )
        cfdtime.append(zer)
    cfdtime = np.array(cfdtime)

    return CFD, cfdtime, fast_filter, IDXerr


@ensure_2d_array
def get_fast_trigger_index(traces, threshold):
    """Find trigger indices where trace crosses threshold.

    Identifies the sample indices where traces transition from below the
    threshold to at or above it, indicating trigger events. The fast
    filter triggers when it reaches the threshold (>=), as in
    `calculate_CFD`: on list-mode data of a 500 MHz module this gave the
    reported trigger for 3 events that > missed, and > never did better.

    Parameters
    ----------
    traces : np.ndarray
        1D or 2D array of trace data. For 2D arrays, shape should be (N, M)
        where N is number of traces and M is number of samples.
    threshold : float
        Threshold value for trigger detection.

    Returns
    -------
    list[np.ndarray]
        List of arrays containing trigger indices for each trace.
        Each array contains the first sample at or above the threshold of
        each crossing.

    Examples
    --------
    >>> traces = np.array([[1, 2, 5, 3], [0, 1, 4, 2]])
    >>> triggers = get_fast_trigger_index(traces, threshold=3)
    >>> print(triggers)  # first samples at or above 3
    """

    trigger_pos = [
        np.argwhere((trace[:-1] < threshold) & (trace[1:] >= threshold)).flatten() + 1
        for trace in traces
    ]
    return trigger_pos


@ensure_2d_array
def calculate_filter(traces, L=0.02, G=0.02, filter_range=0):
    """Calculate PIXIE-16 fast/slow filter response.

    Implements the trapezoidal filter response as described in section 6.1
    of the PIXIE-16 manual (page 81). This filter is used for energy
    determination and timing analysis.

    Parameters
    ----------
    traces : np.ndarray
        Raw input trace data (2 ns samples). Shape (N, M) for N traces
        of M samples each. Trace length M must be a multiple of
        5*2**filter_range.
    L : float, default=0.02
        Rise time (integration length) in microseconds.
    G : float, default=0.02
        Gap time between integration regions in microseconds.
    filter_range : int, default=0
        Filter range (e.g. SlowFilterRange for the energy filter). The
        filter runs on decimated data, where each point is the sum of
        5*2**filter_range samples (2**filter_range FPGA cycles). L and G
        are rounded to multiples of 2**filter_range FPGA cycles, as on
        the Pixie-16, where the filter lengths are given in units of the
        decimated clock.

    Returns
    -------
    np.ndarray
        Filtered traces, expanded back to 2 ns time steps, with the same
        shape (N, M) as the input and aligned with it: the filter is
        causal (eq. 3-1 of the manual), so each output point is placed
        at the last input point that it uses. The first
        (2*L + G - 1)*5*2**filter_range samples (L and G in units of
        2**filter_range FPGA cycles) cannot be calculated and are NaN.
        The output is normalised by L (in FPGA cycles), so that a step of
        height h in the raw trace results in a plateau of 5*h independent
        of filter_range.

    Raises
    ------
    AssertionError
        If trace length is not a multiple of 5, or if L or G are not positive.

    Notes
    -----
    - Timing conversion: microseconds → FPGA cycles (100 MHz, 10ns period)
    - Uses 2ns sampling rate (500 MHz ADC)
    - Filter implements trapezoidal shaping for optimal energy resolution
    """

    # import traces, structure into 2D array
    traces = traces.astype(np.int64)
    NR_traces, length = traces.shape
    input_length = length
    assert length % 5 == 0, "Filter trace length needs to be a multiple of 5"

    # convert microseconds to FPGA clock cycles:
    # dimensional analysis: Xmicrosec x 1000ns/1microsecond x 1FPGAclockcycle/10ns
    # Note 2ns/datapoint, if microsec--> datapoints: L*=500, G*=500
    # L,G must be integers such that they can be used in setting
    # lengths. Round instead of truncating, since e.g. 0.29*100 is
    # 28.999... in floating point.
    #
    # With a filter range, the filter runs on decimated data and L, G
    # are given in units of 2**filter_range FPGA cycles.
    filter_range = int(filter_range)
    decimation = 2**filter_range
    L = int(round(L * 100 / decimation))
    G = int(round(G * 100 / decimation))

    # Ensure a length of integration: L,G>0
    assert L > 0 and G > 0

    # Ensure traces are in appropriate configuration for FPGA cycles too
    traces = convert_trace_to_FPGA(traces, filter_range)

    # Reassert shape here until I verify that convert_trace_to_FPGA doesn't change it
    NR_traces, length = traces.shape

    # leading sum (the last L points) minus trailing sum (L points
    # that end G points earlier) at each position
    S1, _, S3 = _three_sums(traces, L, G)
    result = (S3 - S1).astype(np.float64)

    # normalise by L in FPGA cycles, so that the amplitude does not
    # depend on filter_range
    result /= L * decimation
    # scale to 2 ns timesteps: each decimated point covers
    # 5*2**filter_range samples
    group = 5 * decimation
    result = _expand(result, group)
    # the decimated output j uses the decimated input up to j+2L+G-1
    return _align(result, input_length, (2 * L + G - 1) * group)


@ensure_2d_array
def compute_fast_trigger_validation(
    traces: np.ndarray, L: int, G: int, threshold: int, baseline_index: int = None
) -> dict[str, any]:
    """
    Compute fast trigger validation from trace_analysis.py update_fasttrigger()

    Parameters
    ----------
    traces : np.ndarray
        Raw ADC trace data at 2 ns sampling (500 MHz). Do NOT pre-convert
        with convert_trace_to_FPGA — calculate_filter handles that internally.
        Shape (N, M) for N traces of M samples.
    L : int
        Fast filter L parameter in FPGA units
    G : int
        Fast filter G parameter in FPGA units
    threshold : int
        Trigger threshold value
    baseline_index : int, optional
        Number of FPGA cycles (10 ns) at the start of the trace to use for
        the baseline calculation. If None, it is calculated from the
        first trigger (20 ns before the earliest trigger in all traces).

    Returns
    -------
    dict
        Dictionary with the following keys:

        - ``fast_triggers`` (np.ndarray): filter output at 2 ns rate,
          aligned with the input traces (see `calculate_filter`; the
          first (2L+G-1)*5 samples are NaN)
        - ``trigger_indices`` (list[np.ndarray]): threshold-crossing indices
          in 2 ns samples of the input traces
        - ``trigger_indices_fpga`` (list[np.ndarray]): the same triggers as
          FPGA cycles (10 ns) of the input trace, i.e. indices into
          ``convert_trace_to_FPGA(traces)``
        - ``baseline_stats`` (dict): noise estimates. ``baseline_index`` is in
          FPGA cycles of the input trace (to be used with FPGA traces, e.g.
          in compute_energy_filter), while ``first_trigger_offset`` (the
          end of the range used for the noise estimate) is in 2 ns samples
          of the input trace.
        - ``validation_passed`` (bool)
    """

    # Convert L, G from FPGA units to microseconds for calculate_filter
    L_us = L * 0.01  # Convert FPGA units to microseconds
    G_us = G * 0.01

    if traces.max() == 0:
        return {
            "fast_triggers": None,
            "trigger_indices": None,
            "trigger_indices_fpga": None,
            "baseline_stats": None,
            "validation_passed": False,
        }

    length = len(traces[0])

    # Calculate fast triggers using existing function
    fast_triggers = calculate_filter(traces, L=L_us, G=G_us)

    # Get trigger indices (2 ns samples, the output is aligned with
    # the input trace)
    trigger_indices = get_fast_trigger_index(fast_triggers, threshold)
    trigger_indices_fpga = [t // 5 for t in trigger_indices]
    # the first sample of the filter output that is not NaN
    filter_loss = (2 * int(round(L)) + int(round(G)) - 1) * 5

    # Calculate noise level up to 20 ns (10 samples) before the first trigger
    try:
        first_trigger = min(int(t[0]) for t in trigger_indices if len(t) > 0)
    except ValueError:
        print(
            "[orange3]WARNING[/] No trigger found, using the first 20% of the trace to estimate baseline",
            flush=True,
        )
        # in 2 ns samples
        first_trigger_offset = filter_loss + int((length - filter_loss) * 0.2)
        # in FPGA cycles of the input trace
        default_baseline_index = int(length // 5 * 0.2)
    else:
        first_trigger_offset = first_trigger - 10
        # 20 ns (2 FPGA cycles) before the trigger, in FPGA cycles of the input
        default_baseline_index = first_trigger // 5 - 2

    if baseline_index is None:
        baseline_index = default_baseline_index

    baseline_stats = {}
    if first_trigger_offset > filter_loss:
        noise = fast_triggers[:, filter_loss:first_trigger_offset]
        average_noise = noise.std(axis=1).mean()
        max_noise = noise.max()

        baseline_stats = {
            "baseline_index": baseline_index,
            "average_noise": average_noise,
            "max_noise": max_noise,
            "first_trigger_offset": first_trigger_offset,
            "title": f"Fast Trigger: noise level $\\sigma$={average_noise:.1f} max={max_noise:.1f} before x={first_trigger_offset}",
        }
        validation_passed = True
    else:
        baseline_stats = {
            "baseline_index": 1,
            "title": "Fast Trigger: cannot calculate noise level",
        }
        validation_passed = False

    return {
        "fast_triggers": fast_triggers,
        "trigger_indices": trigger_indices,
        "trigger_indices_fpga": trigger_indices_fpga,
        "baseline_stats": baseline_stats,
        "validation_passed": validation_passed,
    }


def default_peak_sample(peak_sep: int, slow_filter_range: int) -> int:
    """PeakSample that XIA's SDK sets when the energy filter changes.

    Parameters
    ----------
    peak_sep : int
        PeakSep = SlowLength + SlowGap, in decimated points
    slow_filter_range : int
        SlowFilterRange (the exponent R, not 2**R)

    Returns
    -------
    int
        PeakSep - 3 for SlowFilterRange 1, PeakSep - 2 for 2 and 3,
        PeakSep - 1 for 4 and 6 and PeakSep for 5 (PixieSDK,
        channel.cpp). The value can also be set directly, so use the
        one in the settings file where it is known.
    """
    offset = {1: 3, 4: 1, 5: 0, 6: 1}.get(slow_filter_range, 2)
    return peak_sep - offset


@ensure_2d_array
def compute_energy_filter(
    traces_fpga: np.ndarray,
    R: int,
    L: int,
    G: int,
    P: int,
    decay_ns: float,
    trigger_indices: list,
    baseline_index: int,
) -> dict[str, any]:
    """
    Compute energy filter from trace_analysis.py update_energies()

    Parameters
    ----------
    traces_fpga : np.ndarray
        Traces already converted to FPGA cycles
    R : int
        Range parameter (slow filter range = 2**R)
    L : int
        Energy filter L parameter in energy steps
    G : int
        Energy filter G parameter in energy steps
    P : int
        PeakSample of the Pixie-16, in decimated points (energy steps)
        after the trigger. The energy is sampled at the decimated point
        P+1 after the decimated point of the trigger (`trigger_indices`:
        the fast trigger, or with CFD triggering the CFD trigger).
        This matched the energies the Pixie-16 reported in our data
        (SlowFilterRange 1, PeakSample 3, 11 and 76); other values of
        SlowFilterRange were not checked. `default_peak_sample` gives
        the value XIA's SDK sets.
    decay_ns : float
        Decay time in nanoseconds
    trigger_indices : List
        Trigger positions from fast trigger
    baseline_index : int
        Baseline calculation index

    Returns
    -------
    dict
        Dictionary with the following keys:

        - ``energy_traces`` (list[dict]): one dict per trace with
          ``result``, the energy filter in FPGA cycles, aligned with
          ``traces_fpga`` (same length). The filter is causal: each
          point is placed at the last FPGA cycle that it uses, and each
          point of the decimated filter covers 2**R FPGA cycles. Points
          that cannot be calculated from the trace are NaN (the first
          (2L+G-1)*2**R FPGA cycles; for short traces the trace is padded
          with the baseline, which fills those points). ``trigger_pos``
          is the FPGA cycle in ``result`` where the energy is sampled
          (P+1 decimated points after the decimated point of the trigger),
          or None without a trigger. ``trace_index`` is the index of the
          trace.
        - ``energy_values`` (np.ndarray): the energy of each trace (0
          without a trigger)
        - ``baseline``, ``slow_filter_range`` and ``coefficients``
    """

    q = np.exp(-2 / decay_ns)
    slow_filter_range = 2**R

    # Check trace length and padding (exact logic from trace_analysis.py)
    fpga_length = len(traces_fpga[0])
    length = fpga_length // slow_filter_range
    pad_data = False
    pad_length = 0

    if length - 2 * L - G + 1 <= 0:
        print(
            "[orange3]WARNING[/] L, G for energy filter are too large for the supplied trace length and slowfilter range. Padding data",
            flush=True,
        )
        pad_data = True
        pad_length = 2 * (L + G)
        length += 2 * pad_length
    elif length - 2 * L - G + 1 <= 20:
        print(
            "[orange3]WARNING[/] L, G for energy filter are large for the supplied trace length and slowfilter range. Padding data",
            flush=True,
        )
        pad_data = True
        pad_length = L + G
        length += 2 * pad_length

    # Energy calculation coefficients (exact from trace_analysis.py)
    qL = q ** (5 * L * slow_filter_range)
    c2 = 1 - q
    c3 = (1 - q) / (1 - qL)
    c1 = c3 * qL

    # Baseline calculation (exact from trace_analysis.py)
    baseline = [t[:baseline_index].mean() for t in traces_fpga]
    baseline_pad = np.asarray(baseline).mean() * slow_filter_range
    baseline = baseline_pad * (L + G) * 4 * c2

    traces = _decimate(traces_fpga, slow_filter_range)
    if pad_data:
        traces = _pad(traces, pad_length, int(baseline_pad))

    # Energy filter calculation (exact from trace_analysis.py)
    S1, S2, S3 = _three_sums(traces, L, G)
    results = 4 * (-c1 * S1 + c2 * S2 + c3 * S3) - baseline
    # results[:, m] uses the (padded) decimated points up to m+2L+G-1
    offset = 2 * L + G - 1 - pad_length
    aligned = _align_slow(results, fpga_length, slow_filter_range, offset)

    energy_values = np.zeros(len(traces_fpga))
    energy_traces = []
    for i, (result, aligned_result) in enumerate(zip(results, aligned)):
        trigger_pos = None
        if len(trigger_indices[i]):
            # the energy is sampled at the decimated point P+1 after
            # the decimated point of the trigger
            index = int(trigger_indices[i][0]) // slow_filter_range + P + 1
            trigger_pos = index * slow_filter_range
            if 0 <= index - offset < len(result):
                energy_values[i] = result[index - offset]

        energy_traces.append(
            {"result": aligned_result, "trigger_pos": trigger_pos, "trace_index": i}
        )

    return {
        "energy_traces": energy_traces,
        "energy_values": energy_values,
        "baseline": baseline,
        "slow_filter_range": slow_filter_range,
        "coefficients": {"c1": c1, "c2": c2, "c3": c3, "qL": qL},
    }


def compute_three_sums(traces_fpga, R, L, G, baseline_index=50):
    """
    Compute individual S1, S2, S3 sums from trapezoidal energy filter

    This returns the raw sum values (not combined energy) for debugging

    Parameters
    ----------
    traces_fpga : np.ndarray
        Traces already converted to FPGA cycles
    R : int
        Range parameter (slow filter range = 2**R)
    L : int
        Energy filter L parameter in energy steps
    G : int
        Energy filter G parameter in energy steps
    baseline_index : int
        Baseline calculation index

    Returns
    -------
    dict
        ``three_sums_results``: one dict per trace with the trailing
        (S1), gap (S2) and leading (S3) sums. They are aligned with
        ``traces_fpga`` (same length, in FPGA cycles) like the energy
        filter in `compute_energy_filter`: each value is placed at the
        last FPGA cycle of S3, NaN where it cannot be calculated.
    """
    slow_filter_range = 2**R

    # Check trace length and padding
    fpga_length = len(traces_fpga[0])
    length = fpga_length // slow_filter_range
    pad_data = False
    pad_length = 0

    if length - 2 * L - G + 1 <= 0:
        pad_data = True
        pad_length = 2 * (L + G)
        length += 2 * pad_length
    elif length - 2 * L - G + 1 <= 20:
        pad_data = True
        pad_length = L + G
        length += 2 * pad_length

    # Baseline calculation
    baseline = [t[:baseline_index].mean() for t in traces_fpga]
    baseline_pad = np.asarray(baseline).mean() * slow_filter_range

    traces = _decimate(traces_fpga, slow_filter_range)
    if pad_data:
        traces = _pad(traces, pad_length, int(baseline_pad))

    # Raw sums (not weighted) at each position, aligned with the trace
    offset = 2 * L + G - 1 - pad_length
    S1, S2, S3 = (
        _align_slow(S, fpga_length, slow_filter_range, offset)
        for S in _three_sums(traces, L, G)
    )

    three_sums_results = [
        {
            "S1": S1[i],
            "S2": S2[i],
            "S3": S3[i],
            "trace_index": i,
            "original_length": len(traces_fpga[i]),
        }
        for i in range(len(traces))
    ]

    return {"three_sums_results": three_sums_results}


def compute_energy_linearity(
    traces_fpga: np.ndarray,
    trigger_indices: list,
    energy_values: np.ndarray,
    baseline_index: int,
    integration_length: int,
) -> dict[str, any]:
    """
    Compute energy linearity from trace_analysis.py update_energy_linearity()

    Parameters
    ----------
    traces_fpga : np.ndarray
        FPGA converted traces
    trigger_indices : List
        Trigger positions
    energy_values : np.ndarray
        Calculated energy values
    baseline_index : int
        Baseline index
    integration_length : int
        Integration length L parameter

    Returns
    -------
    Dict containing linearity analysis results
    """

    baseline = [t[:baseline_index].mean() for t in traces_fpga]
    baseline = np.asarray(baseline).mean()

    N = len(traces_fpga)
    energy = np.zeros(N)

    for i, trace in enumerate(traces_fpga):
        try:
            trigger_pos = int(trigger_indices[i][0])
        except IndexError:
            trigger_pos = 0
        if trigger_pos:
            if trigger_pos + integration_length < len(trace):
                energy[i] = (
                    trace[trigger_pos : trigger_pos + integration_length].sum()
                    - baseline * integration_length
                )

    # Linearity analysis (exact from trace_analysis.py)
    X = energy
    Y = energy_values

    if len(X) == 0 or len(Y) == 0:
        return {"validation_passed": False, "error": "No data for linearity analysis"}

    mask = X > 0

    # e.g. no triggers found: nothing to fit (polyfit would divide by 0)
    if mask.sum() == 0:
        return {"validation_passed": False, "error": "No valid data points"}

    fit = np.poly1d(np.polyfit(X, Y, 1))
    F = fit(X)

    X = X[mask]
    Y = Y[mask]
    F = F[mask]

    # e.g. the energy was sampled after the end of every trace
    if np.all(Y == Y[0]):
        return {"validation_passed": False, "error": "Calculated energies are constant"}

    r2 = ((F - Y.mean()) ** 2).sum() / ((Y - Y.mean()) ** 2).sum()

    return {
        "X": X,
        "Y": Y,
        "F": F,
        "r2": r2,
        "fit": fit,
        "mask": mask,
        "validation_passed": True,
    }
