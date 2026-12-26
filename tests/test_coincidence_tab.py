"""Headless tests for the "Coincidence Logic" tab of pixie16-scope."""

import csv
import os
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
import pytest  # noqa: E402

pytest.importorskip("PyQt6")
pytest.importorskip("pyqtgraph")

from PyQt6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from pixie16.ui.scope import coincidence_logic_tab  # noqa: E402
from pixie16.ui.scope import data_manager  # noqa: E402

T0 = 1_000_000


@pytest.fixture(scope="module")
def qapp():
    yield QApplication.instance() or QApplication([])


@pytest.fixture
def tab(qapp):
    tab = coincidence_logic_tab.CoincidenceLogicTab(channels=[0, 1, 2])
    tab.update_timer.start(10_000)  # the logic is only calculated while it runs
    yield tab
    tab.update_timer.stop()
    tab.close()
    tab.deleteLater()


def add(tab, channel, timestamp, pulse=True):
    trace = np.full(300, 1000, dtype=np.uint16)
    if pulse:
        trace[100:] = 9000
    tab.add_event_with_trace(
        SimpleNamespace(channel=channel, timestamp=timestamp), trace
    )


def latest(tab, channel_id):
    data = tab.binary_data.get_latest_data()
    channel = f"ch_{channel_id.lower()}"
    return {**data[channel], "time_axis": data[f"{channel}_time_axis"]}


def start_of(signals, step):
    """Time at which a signal turns on, None if it does not."""
    on = np.flatnonzero(signals[step])
    return signals["time_axis"][on[0]] if len(on) else None


def test_each_event_counts_once(tab):
    for i in range(5):
        add(tab, 0, T0 + i * 100_000)
    assert tab.binary_data.ch_a_histogram.total_events == 5
    assert tab.validation_stats["A"]["total_events"] == 5
    _, hist = tab.binary_data.ch_a_histogram.get_histogram(
        "local_fast_trigger", normalize=True
    )
    assert hist.max() == pytest.approx(1)


@pytest.mark.parametrize("first, second", [(0, 1), (1, 0)])
@pytest.mark.parametrize("integer", [int, np.uint64])
def test_both_events_of_a_coincidence_are_validated(tab, first, second, integer):
    add(tab, first, integer(T0))
    assert tab.coincidence_count == 0
    add(tab, second, integer(T0 + 60))

    assert tab.coincidence_count == 1
    for channel_id in "AB":
        assert latest(tab, channel_id)["validated_trig_for_processing"].any()
        assert tab.validation_stats[channel_id] == {
            "total_events": 1,
            "coincident": 1,
            "validated": 1,
        }
    (coincidence,) = tab.coincidence_events
    assert coincidence["time_difference_ns"] == (60 if first == 0 else -60)


def test_first_event_is_replaced_in_the_histogram(tab):
    add(tab, 0, T0)
    add(tab, 1, T0 + 60)
    histogram = tab.binary_data.ch_a_histogram
    assert histogram.total_events == 1
    for step in histogram.logic_steps:
        assert histogram.histograms[step].min() >= 0
        assert histogram.histograms[step].max() <= 2
        assert histogram.histograms[step].any()


def test_events_far_apart_are_no_coincidence(tab):
    """The stretched triggers have to overlap."""
    length = tab.hardware_params["fast_trig_backplane_len"]
    add(tab, 0, T0)
    add(tab, 1, T0 + length)
    assert tab.coincidence_count == 0
    assert not latest(tab, "B")["chan_trig"].any()
    add(tab, 0, T0 + 2 * length - 2)
    assert tab.coincidence_count == 1


def test_timing_follows_the_settings(tab):
    delay = coincidence_logic_tab.COINCIDENCE_DELAY_NS
    tab.hardware_params.update(
        fast_trig_backplane_delay=30,
        fast_trig_backplane_len=200,
        chan_trig_stretch=250,
        external_delay_len=320,
    )
    add(tab, 0, T0)
    add(tab, 1, T0 + 100)
    a, b = latest(tab, "A"), latest(tab, "B")
    for signals, wait in [(a, 100), (b, 0)]:
        trigger = start_of(signals, "local_fast_trigger")
        assert start_of(signals, "fast_trigger_bp") == trigger + 30
        # the coincidence starts with the later trigger
        assert start_of(signals, "chan_trig") == trigger + 30 + wait + delay
        assert start_of(signals, "chan_validation_trig") == start_of(
            signals, "chan_trig"
        )
        assert start_of(signals, "local_fast_for_processing") == trigger + 320


def test_short_external_delay_only_validates_the_later_channel(tab):
    """See the notes in section 7 of the Pixie-16 manual."""
    tab.hardware_params["external_delay_len"] = 150
    add(tab, 0, T0)
    add(tab, 1, T0 + 100)
    assert not latest(tab, "A")["validated_trig_for_processing"].any()
    assert latest(tab, "B")["validated_trig_for_processing"].any()
    assert tab.validation_stats["A"]["coincident"] == 1
    assert tab.validation_stats["A"]["validated"] == 0


def test_short_stretch_only_validates_the_earlier_channel(tab):
    tab.hardware_params["chan_trig_stretch"] = 120
    add(tab, 0, T0)
    add(tab, 1, T0 + 100)
    assert latest(tab, "A")["validated_trig_for_processing"].any()
    assert not latest(tab, "B")["validated_trig_for_processing"].any()


def test_reference_channel_does_not_depend_on_the_order(tab):
    tab.create_coincidence_controls_widget()
    tab.display_mode_combo.setCurrentIndex(1)
    assert tab.display_mode == "reference_channel"

    def difference():
        return start_of(latest(tab, "B"), "local_fast_trigger") - start_of(
            latest(tab, "A"), "local_fast_trigger"
        )

    add(tab, 0, T0)
    add(tab, 1, T0 + 80)
    assert difference() == 80
    add(tab, 1, T0 + 100_000)
    add(tab, 0, T0 + 100_080)
    assert difference() == -80


def test_events_without_a_pulse_are_ignored(tab):
    add(tab, 0, T0, pulse=False)
    add(tab, 1, T0 + 10)
    assert tab.ch_a_event_count == 0
    assert tab.coincidence_count == 0


def test_a_channel_is_not_in_coincidence_with_itself(tab):
    tab.channel_b = tab.channel_a
    add(tab, 0, T0)
    assert tab.coincidence_count == 0


def test_new_settings_start_new_statistics(tab):
    tab.create_coincidence_controls_widget()
    add(tab, 0, T0)
    add(tab, 1, T0)
    tab.ext_delay_spin.setValue(500)
    assert tab.hardware_params["external_delay_len"] == 500
    assert tab.coincidence_count == 0
    assert tab.validation_stats["A"]["total_events"] == 0
    # an event from before does not count anymore
    add(tab, 1, T0 + 10)
    assert tab.coincidence_count == 0


def test_controls_keep_their_values(tab):
    tab.create_coincidence_controls_widget()
    tab.ch_b_combo.setCurrentIndex(2)
    tab.ext_delay_spin.setValue(500)
    tab.set_channels([0, 2])
    tab.create_coincidence_controls_widget()
    assert (tab.channel_a, tab.channel_b) == (0, 2)
    assert tab.ch_b_combo.currentText() == "Ch 2"
    assert tab.ext_delay_spin.value() == 500


def test_no_channels(tab):
    tab.set_channels([])


def test_zoom_turns_auto_scale_off(tab):
    tab._on_user_zoom(None)
    assert not tab.auto_scale
    assert not tab.auto_scale_cb.isChecked()


def test_apply_writes_the_trigger_delay(tab, monkeypatch):
    """And not FastTrigBackplaneEna, a mask of channels for the neighbor modules."""
    monkeypatch.setattr(QMessageBox, "information", lambda *args: None)
    tab.hardware_manager = SimpleNamespace(get_all_parameters=lambda *args: {})
    tab.hardware_params["fast_trig_backplane_delay"] = 30
    tab.create_coincidence_controls_widget()
    written = []
    tab.parameter_changed.connect(lambda *args: written.append(args))
    tab.apply_timing_to_hardware()
    assert written == [
        (name, pytest.approx(value), 0, channel)
        for channel in (0, 1)
        for name, value in [
            ("FtrigoutDelay", 0.03),
            ("FASTTRIGBACKLEN", 0.2),
            ("ChanTrigStretch", 0.25),
            ("ExternDelayLen", 0.31),
        ]
    ]


def test_current_settings_are_shown(tab):
    parameters = {"FASTTRIGBACKLEN": 0.2, "FtrigoutDelay": 0.03, "ExternDelayLen": 0.31}
    tab.hardware_manager = SimpleNamespace(get_all_parameters=lambda *args: parameters)
    tab.create_coincidence_controls_widget()
    text = tab.params_label.text()
    assert "BP Delay: 30ns, BP Len: 200ns, Stretch: unknown, Ext Delay: 310ns" in text


def test_export(tab, monkeypatch, tmp_path):
    monkeypatch.setattr(QMessageBox, "information", lambda *args: None)
    monkeypatch.setattr(
        data_manager,
        "find_data_storage_manager",
        lambda widget: SimpleNamespace(get_save_path=lambda *args: tmp_path / "x.csv"),
    )
    add(tab, 0, T0)
    add(tab, 1, T0 + 60)
    tab.export_timing_data()
    with open(tmp_path / "x.csv", newline="") as f:
        (row,) = csv.DictReader(f)
    assert row["time_difference_ns"] == "60"
    assert row["timestamp_a"] == str(T0)
    assert row["validated_a"] == row["validated_b"] == "True"


def test_plot(tab, capsys):
    add(tab, 0, T0)
    add(tab, 1, T0 + 60)
    tab.update_visualization()
    assert "ERROR" not in capsys.readouterr().out
    x, y = tab.trace_items[("A", "validated_trig_for_processing")].getData()
    assert y.max() > y.min()
    assert "A: 1 events, 100% in coincidence, 100% validated" in (
        tab.hist_stats_label.text()
    )
