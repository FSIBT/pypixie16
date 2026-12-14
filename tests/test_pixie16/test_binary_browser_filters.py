"""Tests of the Filters tab of the binary browser and its analysis.

The Qt tests run offscreen. `test_matches_pixie16_data` compares the
analysis with list-mode data of a Pixie-16; the data is not part of the
repository, except a small sample in tests/files/traces: set
PIXIE16_TRACE_DATA to a directory with list-mode files (with traces) and
their settings files to run it on more data.
"""

import dataclasses
import os
import shutil
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from matplotlib import pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pytest  # noqa: E402

from PyQt6.QtWidgets import QApplication  # noqa: E402

import pixie16  # noqa: E402
from pixie16.analyze import compute_energy_filter, convert_trace_to_FPGA  # noqa: E402
from pixie16.ui.binary_browser.app import BinaryApp  # noqa: E402
from pixie16.ui.binary_browser.filters import (  # noqa: E402
    ChannelFilters,
    analyze_event,
    cycle_fraction,
    energy_sums,
    filters_from_settings,
    module_from_filename,
    settings_file_for,
)

FILES = Path(__file__).parent.parent / "files"
SINGLE_CHANNEL = FILES / "bin" / "split-01.bin"  # channel 9 only, with traces
SETTINGS_SET = FILES / "set" / "pixie16-settings-binary.set"
SETTINGS_JSON = FILES / "json" / "settings_file.json"


def pulse(length=600, start=203, height=1000, tau_samples=150, baseline=400):
    """A step at sample `start` that decays exponentially."""
    x = np.arange(length)
    trace = np.full(length, float(baseline))
    after = x >= start
    trace[after] += height * np.exp(-(x[after] - start) / tau_samples)
    return trace.round().astype(np.int64)


# analysis without Qt
def test_filters_from_set_and_json_agree():
    from_set = filters_from_settings(pixie16.read.load_settings(SETTINGS_SET, 0))
    from_json = filters_from_settings(pixie16.read.load_settings(SETTINGS_JSON, 0))
    assert len(from_set) == len(from_json) == 16
    for a, b in zip(from_set, from_json):
        assert a.tau == pytest.approx(b.tau)
        assert a.copy(tau=0) == b.copy(tau=0)
    ch4 = from_set[4]
    # values of the file: FastLength 2, FastThresh 500, SlowLength 2,
    # SlowGap 15, PeakSample 11, PAFlength 92, TriggerDelay 32,
    # ChanCSRa 9364 (CFD on), PreampTau 0.025
    assert (ch4.fast_length, ch4.fast_gap) == (2, 2)
    assert ch4.trigger_threshold == pytest.approx(500 / (2 * 5))
    assert ch4.fast_filter_threshold == pytest.approx(500 / 2)
    assert (ch4.slow_length, ch4.slow_gap, ch4.slow_filter_range) == (2, 15, 1)
    assert ch4.peak_sample == 11
    assert ch4.trace_delay == 60
    assert ch4.cfd is True and ch4.cfd_threshold == 1
    assert ch4.tau == pytest.approx(0.025)
    assert from_set[0].cfd is False  # ChanCSRa 4


def test_validated_limits_like_the_sdk():
    f = ChannelFilters(
        fast_length=200, fast_gap=0, slow_length=1, slow_gap=200, slow_filter_range=9
    ).validated()
    assert f.fast_length == 126 and f.fast_gap == 1
    assert f.slow_length == 2 and f.slow_gap == 125
    assert f.slow_filter_range == 6


def test_settings_file_for(tmp_path):
    data = tmp_path / "run-pdf-mod2.bin"
    data.touch()
    assert settings_file_for(data) is None
    assert module_from_filename(data) == 2
    assert module_from_filename(tmp_path / "data.bin") == 0
    (tmp_path / "run-pdf.json").touch()
    assert settings_file_for(data) == tmp_path / "run-pdf.json"
    (tmp_path / "run-pdf.set").touch()
    assert settings_file_for(data) == tmp_path / "run-pdf.json"
    (tmp_path / "run-pdf.json").unlink()
    assert settings_file_for(data) == tmp_path / "run-pdf.set"


@pytest.mark.parametrize(
    "data, settings",
    [
        # ROOTS 2022: settings of trace runs end in -pdf
        (
            "RUN-2022-09-09-00000-binary-2022-09-09-11-48-29-mod0.bin",
            "RUN-2022-09-09-00000-settings-2022-09-09-11-48-29-pdf.json",
        ),
        # ROOTS today: a label after the time, no -pdf
        (
            "RUN-2026-12-11-00013-binary-2026-12-11-20-02-37-with-cfd-mod0.bin",
            "RUN-2026-12-11-00013-settings-2026-12-11-20-02-37-with-cfd.json",
        ),
    ],
)
def test_settings_file_for_roots_runs(tmp_path, data, settings):
    (tmp_path / data).touch()
    assert settings_file_for(tmp_path / data) is None
    (tmp_path / settings).touch()
    # an initial file of another time does not match
    (tmp_path / settings.replace("-2", "-3", 1)).touch()
    assert settings_file_for(tmp_path / data) == tmp_path / settings


def test_energy_sums_match_the_energy_filter():
    """Phase 0 of energy_sums is what compute_energy_filter samples."""
    trace = pulse(length=1000)
    f = ChannelFilters(
        fast_length=4,
        fast_gap=2,
        trigger_threshold=50,
        slow_length=5,
        slow_gap=3,
        peak_sample=8,
    )
    a = analyze_event(trace, f)
    assert a.fast_trigger is not None
    fpga = convert_trace_to_FPGA(trace[np.newaxis, :])
    reference = compute_energy_filter(
        fpga,
        R=f.slow_filter_range,
        L=f.slow_length,
        G=f.slow_gap,
        P=f.peak_sample,
        decay_ns=f.tau * 1000,
        trigger_indices=[np.array([a.fast_trigger_cycle])],
        baseline_index=a.fast_trigger_cycle - f.fast_length - f.fast_gap,
    )
    assert a.energy == pytest.approx(reference["energy_values"][0])
    # the sums are the sums of the decimated points of each phase
    d = 2**f.slow_filter_range
    end = a.fast_trigger_cycle + (f.peak_sample + 1) * d
    sums = energy_sums(fpga[0], f.slow_filter_range, f.slow_length, f.slow_gap, end)
    assert sums.shape == (d, 3)
    for p, (S1, S2, S3) in enumerate(sums):
        stop = p + ((end - p) // d + 1) * d
        L, G = f.slow_length * d, f.slow_gap * d
        assert S3 == fpga[0, stop - L : stop].sum()
        assert S2 == fpga[0, stop - L - G : stop - L].sum()
        assert S1 == fpga[0, stop - 2 * L - G : stop - L - G].sum()


def test_the_filters_are_aligned_with_the_trace():
    start = 203
    trace = pulse(start=start)
    f = ChannelFilters(fast_length=4, fast_gap=2, trigger_threshold=50, cfd=True)
    a = analyze_event(trace, f)
    assert len(a.fast_filter) == len(a.cfd) == len(a.energy_filter) == len(trace)
    # the filters are causal: nothing before the FPGA cycle of the step
    first_cycle = start // 5
    before = a.fast_filter[: 5 * first_cycle]
    assert np.all(np.isnan(before) | (before == 0))
    # the fast filter reacts in the cycle of the step
    assert a.fast_filter[5 * first_cycle] > 0
    assert 5 * first_cycle <= a.fast_trigger < start + 5 * f.fast_length
    # the CFD zero crossing is just after the start of the pulse
    assert start < a.cfd_zero < start + f.cfd_B + f.cfd_D
    assert a.energy_point == 5 * (a.fast_trigger_cycle + (f.peak_sample + 1) * 2)


def test_hardware_values_and_phase():
    trace = pulse(length=1000)
    f = ChannelFilters(
        fast_length=4,
        fast_gap=2,
        trigger_threshold=50,
        slow_length=5,
        slow_gap=3,
        peak_sample=8,
        cfd=True,
    )
    a = analyze_event(trace, f)
    c, fraction = cycle_fraction(a.cfd_zero)
    # a Pixie-16 that triggered as we calculate: CFD_fraction in the
    # cycle TraceDelay + FastLength + FastGap - 10
    trace_delay = c - f.fast_length - f.fast_gap + 10
    f = f.copy(trace_delay=trace_delay)
    event = {
        "energy": 1234,
        "CFD_fraction": fraction,
        "CFD_error": False,
        "Esum_trailing": a.sums[1][0],
        "Esum_gap": a.sums[1][1],
        "Esum_leading": a.sums[1][2],
    }
    b = analyze_event(trace, f, event)
    assert b.hardware["cfd_zero"] == pytest.approx(a.cfd_zero)
    assert b.hardware["energy"] == 1234
    assert not np.array_equal(a.sums[0], a.sums[1])
    assert b.phase == 1
    # without the CFD, the Pixie-16 triggers in the cycle TraceDelay - 7
    c = analyze_event(trace, f.copy(cfd=False), {"energy": 1})
    assert c.hardware["fast_trigger"] == 5 * (trace_delay - 7)
    assert "cfd_zero" not in c.hardware


# Qt
@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    yield app


@pytest.fixture
def qt_exceptions(monkeypatch):
    exceptions = []
    monkeypatch.setattr(sys, "excepthook", lambda *args: exceptions.append(args[1]))
    yield exceptions
    assert exceptions == []


@pytest.fixture
def browser(qapp, qt_exceptions):
    window = BinaryApp(app=qapp)
    yield window
    window.close()
    window.deleteLater()
    plt.close("all")


@pytest.fixture
def data_with_settings(tmp_path):
    """A list-mode file with a settings file next to it, as the GUIs save them."""
    data = tmp_path / "run-pdf-mod0.bin"
    shutil.copy(SINGLE_CHANNEL, data)
    shutil.copy(SETTINGS_SET, tmp_path / "run-pdf.set")
    return data


def test_open_file_loads_the_settings_next_to_it(browser, data_with_settings):
    assert not browser.reset_settings_action.isEnabled()
    browser.open_file(data_with_settings)
    view = browser.filterview
    assert view.settings_file == data_with_settings.with_name("run-pdf.set")
    assert browser.reset_settings_action.isEnabled()
    expected = filters_from_settings(pixie16.read.load_settings(SETTINGS_SET, 0))[9]
    assert view.channel() == 9
    assert view.current_filters() == expected
    assert view.widgets["fast_length"].value() == expected.fast_length
    assert view.widgets["cfd"].isChecked() == expected.cfd
    assert view.analysis is not None
    assert "Pixie-16" in view.info.text()


def test_open_file_without_settings(browser):
    browser.open_file(SINGLE_CHANNEL)
    view = browser.filterview
    assert view.settings_file is None
    assert view.current_filters() == ChannelFilters()
    assert len(view.rows) == 5
    assert view.analysis is not None


def test_parameter_change_updates_the_traces_and_reset(browser, data_with_settings):
    browser.open_file(data_with_settings)
    view = browser.filterview
    before = view.analysis
    original = view.current_filters()

    view.set_parameter("fast_length", original.fast_length + 6)
    assert view.current_filters().fast_length == original.fast_length + 6
    after = view.analysis
    assert not np.array_equal(
        np.nan_to_num(before.fast_filter), np.nan_to_num(after.fast_filter)
    )

    view.set_parameter("slow_gap", original.slow_gap + 10)
    assert view.current_filters().slow_gap == original.slow_gap + 10
    assert not np.array_equal(
        np.nan_to_num(view.analysis.energy_filter), np.nan_to_num(after.energy_filter)
    )

    view.set_parameter("cfd", False)
    assert view.analysis.cfd is None

    browser.reset_settings_action.trigger()
    assert view.current_filters() == original
    assert view.widgets["fast_length"].value() == original.fast_length
    assert np.array_equal(
        np.nan_to_num(view.analysis.fast_filter), np.nan_to_num(before.fast_filter)
    )


def test_the_plotted_traces_are_aligned(browser, data_with_settings):
    browser.open_file(data_with_settings)
    view = browser.filterview
    axes = view.plot.fig.axes
    assert len(axes) == 4  # trace, fast filter, CFD, energy filter
    length = len(view.analysis.trace)
    for ax in axes:
        (line,) = [line for line in ax.lines if len(line.get_xdata()) > 2]
        assert np.array_equal(line.get_xdata(), np.arange(length))
    # the markers on the trace are where the filters trigger
    marker_x = {line.get_xdata()[0] for line in axes[0].lines[1:]}
    assert view.analysis.fast_trigger in marker_x
    assert view.analysis.cfd_zero in marker_x
    assert view.analysis.energy_point in marker_x

    view.panel_boxes["CFD"].setChecked(False)
    assert len(view.plot.fig.axes) == 3
    view.panel_boxes["fast filter"].setChecked(False)
    view.panel_boxes["energy filter"].setChecked(False)
    assert len(view.plot.fig.axes) == 1


def test_load_settings_file_and_events(browser, tmp_path):
    browser.open_file(SINGLE_CHANNEL)
    view = browser.filterview
    assert browser.load_settings_file(SETTINGS_JSON)
    assert view.settings_file == SETTINGS_JSON
    assert browser.load_settings_file(tmp_path / "missing.set") is False
    assert view.settings_file == SETTINGS_JSON

    view.event.setValue(3)
    assert view.analysis.trace.shape[0] > 0
    row = int(view.rows[3])
    view.event.setValue(0)
    view.show_row(row)
    assert view.event.value() == 3


def test_filters_tab_shows_the_selected_event(browser):
    browser.open_file(SINGLE_CHANNEL)
    view = browser.filterview
    row = int(view.rows[2])
    browser.dataview.selectRow(row)
    browser.tabs.setCurrentWidget(view)
    assert view.event.value() == 2


# A sample of real data: the first 40 events of the self-triggered
# channels of two trace runs (CFD on and off) of a 500 MHz module that
# runs a custom firmware with the CFD weight w = 5/16.
SAMPLE = FILES / "traces"
SAMPLE_CFD_WEIGHT = 5 / 16
# The firmwares we have data of: XIA's (w = 1) and the custom one. The
# data and settings files do not say which firmware took them.
CFD_WEIGHTS = (1, SAMPLE_CFD_WEIGHT)


def _pairs(directory):
    pairs = []
    for data in sorted(Path(directory).glob("**/*-mod0.bin")):
        settings = settings_file_for(data)
        if settings is not None:
            pairs.append((data, settings))
    return pairs


def _trace_data():
    directory = os.environ.get("PIXIE16_TRACE_DATA")
    return _pairs(directory) if directory else []


def _compare(data_file, settings, cfd_w, minimum=0.8):
    """Fractions of the events where we find what the Pixie-16 reported."""
    filters = filters_from_settings(
        pixie16.read.load_settings(settings, 0), cfd_w=cfd_w
    )
    data = pixie16.read.read_list_mode_data(data_file, check_consistency=False)
    data = data[data["trace"].notna()]
    checked = 0
    for channel, events in data.groupby("channel"):
        f = filters[int(channel)]
        if f.external_trigger:
            # aligned to an external trigger: nothing to compare
            continue
        n = fast = cfd = sums = 0
        for event in events.to_dict("records"):
            a = analyze_event(event["trace"], f, event)
            hw = a.hardware
            n += 1
            if "fast_trigger" in hw and a.fast_trigger is not None:
                fast += a.fast_trigger_cycle == hw["fast_trigger"] // 5
            if "cfd_zero" in hw and a.cfd_zero is not None:
                cfd += abs(a.cfd_zero - hw["cfd_zero"]) < 0.01
            sums += a.phase is not None
        if n < 20:
            # too few events to say anything
            continue
        if f.cfd:
            assert cfd / n >= minimum, (channel, cfd, n)
        else:
            assert fast / n >= minimum, (channel, fast, n)
        assert sums / n >= minimum, (channel, sums, n)
        checked += 1
    return checked


def _best_cfd_weight(data_file, settings):
    """The w of CFD_WEIGHTS that reproduces more CFD times of the data."""
    filters = filters_from_settings(pixie16.read.load_settings(settings, 0))
    data = pixie16.read.read_list_mode_data(data_file, check_consistency=False)
    data = data[data["trace"].notna()]
    events = [
        (filters[int(e["channel"])], e)
        for e in data.to_dict("records")
        if filters[int(e["channel"])].cfd
    ][:50]

    def matches(w):
        ok = 0
        for f, e in events:
            a = analyze_event(e["trace"], dataclasses.replace(f, cfd_w=w), e)
            ok += (
                a.cfd_zero is not None
                and "cfd_zero" in a.hardware
                and abs(a.cfd_zero - a.hardware["cfd_zero"]) < 0.01
            )
        return ok

    return max(CFD_WEIGHTS, key=matches)


@pytest.mark.parametrize(
    "data_file, settings", _pairs(SAMPLE), ids=lambda p: getattr(p, "stem", "")
)
def test_matches_pixie16_sample(data_file, settings):
    """On the sample we find what the Pixie-16 reported.

    On the full runs of the sample the CFD zero crossing agreed within
    0.01 samples for 87-93% of the events (CFD on), the fast trigger
    cycle for 94-100% (CFD off) and the energy sums for 93-100%; on the
    sample for at least 82%.
    """
    assert _compare(data_file, settings, SAMPLE_CFD_WEIGHT) == 5


def test_sample_needs_the_cfd_weight_of_its_firmware():
    """With XIA's w = 1 the CFD times of the sample are wrong."""
    data_file = next(SAMPLE.glob("*-with-cfd-mod0.bin"))
    settings = settings_file_for(data_file)
    assert _best_cfd_weight(data_file, settings) == SAMPLE_CFD_WEIGHT
    with pytest.raises(AssertionError):
        _compare(data_file, settings, 1)


@pytest.mark.skipif(not _trace_data(), reason="set PIXIE16_TRACE_DATA to run")
@pytest.mark.parametrize(
    "data_file, settings", _trace_data(), ids=lambda p: getattr(p, "stem", "")
)
def test_matches_pixie16_data(data_file, settings):
    """With the settings of the data, we find what the Pixie-16 reported.

    On our data (500 MHz modules, SlowFilterRange 1; w = 1 for XIA's
    firmware, w = 5/16 for the custom one) most channels agree for
    85-100% of the events. Two kinds of channels agree less: with many
    small pulses (around 100 ADC units) the Pixie-16 often found the CFD
    zero crossing one or more FPGA cycles earlier than we do (72-85%),
    and in some runs channel 9 had 70-85% of the fast triggers. Three
    runs of July and August 2023 are below 65% on one channel.
    """
    _compare(data_file, settings, _best_cfd_weight(data_file, settings), minimum=0.65)
