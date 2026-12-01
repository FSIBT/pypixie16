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
    FF_delay=0,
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
        Time axis for traces. If None, creates linear time axis in nanoseconds.
    CFD_threshold : float, optional
        CFD threshold for zero-crossing detection. If None (default), any
        value above 0 passes.
    FF_threshold : float, optional
        Fast filter threshold for event validation. If None (default), any
        value above 0 passes.
    Lf : float, default=0.02
        Fast filter integration time in microseconds.
    Gf : float, default=0.02
        Fast filter gap time in microseconds.
    w : int, default=1
        CFD weight parameter (FPGA constant).
    B : int, default=5
        CFD baseline parameter (FPGA constant).
    D : int, default=5
        CFD delay parameter (FPGA constant).
    L : int, default=1
        CFD length parameter (FPGA constant).
    Nbkgd : int, default=10
        Number of background samples for noise checking.
    FF_delay : int, default=0
        Fast filter delay offset.
    CFD_delay : int, default=0
        CFD delay offset.

    Returns
    -------
    tuple[np.ndarray, np.ndarray, np.ndarray, list]
        CFD : CFD trace data, shape (N, M-B-D-L+1)
        cfdtime : zero-crossing time for each trace (None if not found)
        FF : Fast filter output used in calculation
        IDXerr : List of trace indices with CFD errors

        For 1D input, CFD and FF are 1D, cfdtime is a single value and
        IDXerr is still a list (empty or ``[0]``).

    Notes
    -----
    This implementation follows the PIXIE-16 manual section 3.3.8.2 (page 47).
    The algorithm is optimized for the 500 MHz ADC version.
    """

    # no threshold given: accept any value above 0
    if CFD_threshold is None:
        CFD_threshold = np.nextafter(0, 1)
    if FF_threshold is None:
        FF_threshold = np.nextafter(0, 1)

    traces = traces.astype(np.int64)
    NR_traces, length = traces.shape

    # we are skipping the first B+D data points, so the CFD array will
    # be shorter, adjusting the time array accordingly
    if t is None:
        t2 = np.linspace(0, 2 * (traces.shape[1] - 1), traces.shape[1])  # in ns
        t2 = t2[B + D :]
    else:
        t2 = t[B + D :]

    # create an empty array of the correct length
    CFD = np.zeros((NR_traces, length - B - D - L + 1))
    cfdtime = []
    # calculate the CFD, see section 3.3.8.2, page 47 of the PIXIE
    # manual do as much as possible using numpy, one probably can and
    # should get rid of the for-loop here too, just not sure at the
    # moment how to do it
    for k in range(B + D, length - L):
        CFD[:, k - B - D] = w * (
            traces[:, k : k + L + 1].sum(axis=1)
            - traces[:, k - B : k - B + L + 1].sum(axis=1)
        ) - (
            traces[:, k - D : k - D + L + 1].sum(axis=1)
            - traces[:, k - D - B : k - D - B + L + 1].sum(axis=1)
        )

    # now find the zero crossing
    low = 0
    CFDerror = 0
    IDXerr = []
    cfdtimeIDX = []

    # Lf and Gf go into fast_filter, we now want them in microseconds!
    fast_filter = calculate_filter(traces, Lf, Gf)
    for i, (CFDtrace, FFtrace) in enumerate(zip(CFD, fast_filter)):
        FFtrace = FFtrace[FF_delay:]
        CFDtrace = CFDtrace[CFD_delay:]

        # check that the first N points of the fast filter (noise) is below threshold
        # 30 is an arbitrary number here, but the PIXIE should always record some noise first
        if (
            FFtrace[:Nbkgd].max() > FF_threshold
            or CFDtrace[:Nbkgd].max() > CFD_threshold
        ):
            # print('Warning: CFD analysis theshold too low?', CFDtrace[:Nbkgd].max(),i)
            low += 1

        # all zero crossings from poitive to negative
        zero_crossings = np.where(np.diff(np.signbit(CFDtrace).astype(int)) > 0)[0]
        if zero_crossings.size == 0:
            CFDerror += 1
            cfdtime.append(None)
            IDXerr.append(i)
            continue

        # find first index where the CFD trace is above the threshold
        try:
            FF_trigger_index = np.where(FFtrace >= FF_threshold)[0][0]
            CFD_trigger_index = (
                np.where(np.diff(CFDtrace >= CFD_threshold).astype(int) > 0)[0] + 1
            )
            CFD_trigger_index = CFD_trigger_index[CFD_trigger_index > FF_trigger_index][
                0
            ]
            left = zero_crossings[zero_crossings > CFD_trigger_index][0]
            right = left + 1
            zer = t2[left] + CFDtrace[left] * (t2[right] - t2[left]) / (
                CFDtrace[left] - CFDtrace[right]
            )
        except IndexError:
            CFDerror += 1
            cfdtime.append(None)
            IDXerr.append(i)
            continue

        cfdtime.append(zer)
        cfdtimeIDX.append(i)
    cfdtime = np.array(cfdtime)

    # print("Calculated CFD errors = ", CFDerror)
    # print("Events with noise above fast filter threshold = ", low)

    return CFD, cfdtime, fast_filter, IDXerr


@ensure_2d_array
def get_fast_trigger_index(traces, threshold):
    """Find trigger indices where trace crosses threshold.

    Identifies the sample indices where traces transition from below to above
    the specified threshold value, indicating trigger events.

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
        Each array contains the sample indices where threshold crossing occurs.

    Examples
    --------
    >>> traces = np.array([[1, 2, 5, 3], [0, 1, 4, 2]])
    >>> triggers = get_fast_trigger_index(traces, threshold=3)
    >>> print(triggers)  # Indices where traces cross above 3
    """

    trigger_pos = [
        np.argwhere((trace[:-1] < threshold) & (trace[1:] > threshold)).flatten() + 1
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
        Filtered traces, expanded back to 2 ns time steps, with shape
        (N, M - (2*L + G - 1)*5*2**filter_range) where L and G are in
        units of 2**filter_range FPGA cycles.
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

    # create an empty array of the correct length
    result = np.zeros((NR_traces, length - 2 * L - G + 1))

    # do as much as possible using numpy, one probably can and should
    # get rid of the for-loop here too, just not sure at the moment
    # how to do it
    for k in range(2 * L + G - 1, length):
        result[:, k - 2 * L - G + 1] = traces[:, k - L + 1 : k + 1].sum(
            axis=1
        ) - traces[:, k - 2 * L - G + 1 : k - L - G + 1].sum(axis=1)

    # scale to 2 ns timesteps: each decimated point covers
    # 5*2**filter_range samples
    result = np.repeat(result, 5 * decimation, axis=1)
    # normalise by L in FPGA cycles, so that the amplitude does not
    # depend on filter_range
    result = result / (L * decimation)

    return result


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

        - ``fast_triggers`` (np.ndarray): filter output at 2 ns rate
          (repeat-expanded)
        - ``trigger_indices`` (list[np.ndarray]): threshold-crossing indices
          in the 2 ns filter output (shorter than input by (2L+G-1)*5 samples)
        - ``trigger_indices_fpga`` (list[np.ndarray]): the same triggers as
          FPGA cycles (10 ns) of the input trace, i.e. indices into
          ``convert_trace_to_FPGA(traces)``
        - ``baseline_stats`` (dict): noise estimates. ``baseline_index`` is in
          FPGA cycles of the input trace (to be used with FPGA traces, e.g.
          in compute_energy_filter), while ``first_trigger_offset`` (the
          range used for the noise estimate) is in 2 ns samples of the
          filter output.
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

    # Get trigger indices (2 ns samples of the filter output)
    trigger_indices = get_fast_trigger_index(fast_triggers, threshold)

    # The filter output at index i is calculated from the FPGA cycles
    # up to (i // 5 + 2L + G - 1) of the input trace, so we convert the
    # trigger indices to FPGA cycles of the input trace
    filter_loss = (2 * int(round(L)) + int(round(G)) - 1) * 5  # in 2 ns samples
    trigger_indices_fpga = [(t + filter_loss) // 5 for t in trigger_indices]

    # Calculate noise level up to 20 ns (10 samples) before the first trigger
    try:
        first_trigger = min(int(t[0]) for t in trigger_indices if len(t) > 0)
    except ValueError:
        print(
            "[orange3]WARNING[/] No trigger found, using the first 20% of the trace to estimate baseline",
            flush=True,
        )
        # in 2 ns samples of the filter output
        first_trigger_offset = int(fast_triggers.shape[1] * 0.2)
        # in FPGA cycles of the input trace
        default_baseline_index = int(length // 5 * 0.2)
    else:
        first_trigger_offset = first_trigger - 10
        # 20 ns (2 FPGA cycles) before the trigger, in FPGA cycles of the input
        default_baseline_index = (first_trigger + filter_loss) // 5 - 2

    if baseline_index is None:
        baseline_index = default_baseline_index

    baseline_stats = {}
    if first_trigger_offset > 0:
        average_noise = [r[:first_trigger_offset].std() for r in fast_triggers]
        average_noise = np.asarray(average_noise).mean()

        max_noise = [r[:first_trigger_offset].max() for r in fast_triggers]
        max_noise = np.asarray(max_noise).max()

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
        Peak sample parameter in energy steps
    decay_ns : float
        Decay time in nanoseconds
    trigger_indices : List
        Trigger positions from fast trigger
    baseline_index : int
        Baseline calculation index

    Returns
    -------
    Dict containing energy filter results
    """

    q = np.exp(-2 / decay_ns)
    slow_filter_range = 2**R

    # Check trace length and padding (exact logic from trace_analysis.py)
    length = len(traces_fpga[0]) // slow_filter_range
    pad_data = False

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

    energy_values = np.zeros(len(traces_fpga))
    energy_traces = []

    for i, trace in enumerate(traces_fpga):
        # Convert to avoid overflows (exact from trace_analysis.py)
        trace = trace.astype(np.int64)

        # Handle slow filter range grouping
        N = (trace.shape[0] // slow_filter_range) * slow_filter_range
        trace = trace[:N].reshape(
            trace.shape[0] // slow_filter_range, slow_filter_range
        )
        trace = trace.sum(axis=1)

        if pad_data:
            pad = np.ones(pad_length) * int(baseline_pad)
            trace = np.concatenate([pad, trace, pad])

        result = np.zeros(length - 2 * L - G + 1)

        # Calculate trigger position in new time units
        trigger_pos = None
        if len(trigger_indices[i]):
            trigger_pos = (
                int(trigger_indices[i][0]) // slow_filter_range - 2 * L - G + P
            )
            if pad_data:
                trigger_pos += pad_length

        # Energy filter calculation (exact from trace_analysis.py)
        for k in range(2 * L + G - 1, length):
            S1 = trace[k - 2 * L - G + 1 : k - L - G + 1].sum()
            S2 = trace[k - L - G + 1 : k - L + 1].sum()
            S3 = trace[k - L + 1 : k + 1].sum()

            result[k - 2 * L - G + 1] = 4 * (-c1 * S1 + c2 * S2 + c3 * S3) - baseline

            if trigger_pos is not None and k - 2 * L - G + 1 == trigger_pos:
                energy_values[i] = result[k - 2 * L - G + 1]

        energy_traces.append(
            {"result": result, "trigger_pos": trigger_pos, "trace_index": i}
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
    Dict containing S1, S2, S3 traces for each input trace
    """
    slow_filter_range = 2**R

    # Check trace length and padding
    length = len(traces_fpga[0]) // slow_filter_range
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

    three_sums_results = []

    for i, trace in enumerate(traces_fpga):
        trace = trace.astype(np.int64)

        # Handle slow filter range grouping
        N = (trace.shape[0] // slow_filter_range) * slow_filter_range
        trace = trace[:N].reshape(
            trace.shape[0] // slow_filter_range, slow_filter_range
        )
        trace = trace.sum(axis=1)

        if pad_data:
            pad = np.ones(pad_length) * int(baseline_pad)
            trace = np.concatenate([pad, trace, pad])

        # Initialize result arrays
        result_length = length - 2 * L - G + 1
        S1_trace = np.zeros(result_length)
        S2_trace = np.zeros(result_length)
        S3_trace = np.zeros(result_length)

        # Calculate S1, S2, S3 for each position
        for k in range(2 * L + G - 1, length):
            pos = k - 2 * L - G + 1

            # Raw sums (not weighted)
            S1 = trace[k - 2 * L - G + 1 : k - L - G + 1].sum()
            S2 = trace[k - L - G + 1 : k - L + 1].sum()
            S3 = trace[k - L + 1 : k + 1].sum()

            S1_trace[pos] = S1
            S2_trace[pos] = S2
            S3_trace[pos] = S3

        three_sums_results.append(
            {
                "S1": S1_trace,
                "S2": S2_trace,
                "S3": S3_trace,
                "trace_index": i,
                "original_length": len(traces_fpga[i]),
            }
        )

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
