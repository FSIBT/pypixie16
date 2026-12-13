"""Headless tests for the pixie16-scope application.

These run the real PixieScopeApp in dummy mode on the offscreen Qt
platform; no hardware or XIA SDK is needed.
"""

import json
import os
import signal
import threading
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

pytest.importorskip("PyQt6")
pytest.importorskip("pyqtgraph")

from PyQt6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from pixie16.ui.scope import app as app_module  # noqa: E402
from pixie16.ui.scope.data_manager import DataSettingsManager  # noqa: E402

BIN_DIR = os.path.join(os.path.dirname(__file__), "files", "bin")
BIN_FILE = os.path.join(BIN_DIR, "pixie16_binary_data-00.bin")
BIN_FILE_LARGE = os.path.join(BIN_DIR, "pixie16_binary_data-full.bin")


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


def process_events(qapp, seconds=0.0):
    """Run the Qt event loop for (at least) the given time."""
    deadline = time.monotonic() + seconds
    qapp.processEvents()
    while time.monotonic() < deadline:
        qapp.processEvents()
        time.sleep(0.005)
    qapp.processEvents()


def wait_until(qapp, predicate, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        qapp.processEvents()
        if predicate():
            return True
        time.sleep(0.01)
    qapp.processEvents()
    return predicate()


@pytest.fixture
def dialogs():
    """Message boxes the scope tried to show (title, text)."""
    return []


@pytest.fixture
def make_scope(qapp, tmp_path, monkeypatch, dialogs):
    """Factory for dummy-mode scopes that are always closed afterwards."""
    # Keep auto-save output and QSettings out of the user's directories
    monkeypatch.setattr(
        app_module,
        "DataSettingsManager",
        lambda: DataSettingsManager({"data_directory": str(tmp_path)}),
    )
    # A modal dialog would block the headless test forever
    for name in ("critical", "warning", "information", "question"):
        monkeypatch.setattr(
            QMessageBox,
            name,
            staticmethod(
                lambda *args, _name=name, **kwargs: (
                    dialogs.append((_name, args[1:3])) or QMessageBox.StandardButton.No
                )
            ),
        )
    old_handlers = {
        sig: signal.getsignal(sig)
        for sig in (signal.SIGINT, signal.SIGTERM, getattr(signal, "SIGHUP", None))
        if sig is not None
    }
    scopes = []

    def factory(channels=(0, 1, 2, 3)):
        scope = app_module.PixieScopeApp(
            dummy_mode=True, physical_slot=2, channels=list(channels)
        )
        scopes.append(scope)
        return scope

    yield factory

    for scope in scopes:
        scope.close()
        scope.deleteLater()
    process_events(qapp)
    for sig, handler in old_handlers.items():
        signal.signal(sig, handler)


@pytest.fixture
def scope(make_scope):
    return make_scope()


def load_binary_file(qapp, scope, filename=BIN_FILE):
    loader = scope.binary_loader
    loader._start_background_loading(filename)
    assert wait_until(qapp, loader.is_using_binary_data, timeout=10)
    assert wait_until(qapp, lambda: not loader.loading_thread.isRunning())
    return loader


# --------------------------------------------------------------------------
# startup, close and mode switching
# --------------------------------------------------------------------------


def test_startup_and_close(scope, qapp):
    assert scope.current_mode == "list_mode"
    assert scope.is_acquiring is False
    scope.close()
    process_events(qapp)
    assert scope.is_acquiring is False


def test_plot_timers_only_run_while_acquiring(scope, qapp):
    plotter = scope.spectrum_tab
    coincidence = plotter.coincidence_tab

    def active():
        return plotter.update_timer.isActive() or coincidence.update_timer.isActive()

    assert not active()
    for index in range(plotter.tab_widget.count()):
        plotter.tab_widget.setCurrentIndex(index)
        process_events(qapp)
        assert not active(), plotter.tab_widget.tabText(index)

    scope.start_acquisition()
    assert plotter.update_timer.isActive()
    scope.stop_acquisition()
    assert not active()


@pytest.mark.parametrize("channels", [(0, 1, 2, 3), (2, 5)])
def test_channel_list_unchanged_at_startup_and_mode_switch(make_scope, channels):
    scope = make_scope(channels)
    assert scope.channel_numbers == list(channels)

    scope.mode_combo.setCurrentText("MCA Mode")
    assert scope.current_mode == "mca_mode"
    scope.mode_combo.setCurrentText("List Mode")
    assert scope.current_mode == "list_mode"

    assert scope.channel_numbers == list(channels)
    assert scope.spectrum_tab.channels == list(channels)


# --------------------------------------------------------------------------
# Apply batch
# --------------------------------------------------------------------------


def test_apply_while_stopped_does_not_start_acquisition(scope, qapp):
    started = []
    scope.pixie_hw.hw_manager.start_mode = lambda mode: started.append(mode) or True

    scope.apply_all_parameters("TRIGGER_THRESHOLD", 500, 0, 1)
    scope._apply_timer.stop()
    scope._execute_apply_batch()

    assert scope.is_acquiring is False
    assert started == []
    assert scope.start_btn.isEnabled()


def test_apply_while_running_restarts_acquisition(scope, qapp):
    scope.start_acquisition()
    assert scope.is_acquiring is True

    scope.apply_all_parameters("TRIGGER_THRESHOLD", 500, 0, 1)
    scope._apply_timer.stop()
    scope._execute_apply_batch()

    assert scope.is_acquiring is True
    assert scope.stop_btn.isEnabled()
    scope.stop_acquisition()
    assert scope.is_acquiring is False


# --------------------------------------------------------------------------
# binary replay
# --------------------------------------------------------------------------


def test_loading_thread_keeps_qthread_finished_signal():
    from pixie16.ui.scope.binary_loader import BinaryLoadingThread

    # Redefining QThread.finished with a different signature hides the
    # built-in signal that Qt emits when the thread ends.
    assert "finished" not in BinaryLoadingThread.__dict__


def test_binary_file_loads_in_background(scope, qapp):
    loader = load_binary_file(qapp, scope)
    assert loader.total_events > 0
    assert loader.loading_thread.isFinished()


def record_processed_events(scope, monkeypatch):
    """Replace process_list_mode_event, recording the thread it runs in."""
    calls = []
    monkeypatch.setattr(
        scope,
        "process_list_mode_event",
        lambda event: calls.append((event, threading.get_ident())),
    )
    return calls


def test_replay_runs_to_completion_on_gui_thread(scope, qapp, monkeypatch):
    loader = load_binary_file(qapp, scope, BIN_FILE_LARGE)
    loader.rate_spin.setValue(100000)
    calls = record_processed_events(scope, monkeypatch)

    scope.start_acquisition()
    assert scope.is_acquiring
    assert wait_until(qapp, lambda: not scope.is_acquiring, timeout=10)

    assert len(calls) == loader.total_events
    assert {thread for _, thread in calls} == {threading.get_ident()}
    assert scope.start_btn.isEnabled()
    assert not loader.replay_thread.isRunning()
    assert not scope.spectrum_tab.update_timer.isActive()


def test_replay_stop_discards_queued_batches(scope, qapp, monkeypatch):
    loader = load_binary_file(qapp, scope, BIN_FILE_LARGE)
    loader.rate_spin.setValue(10)  # 1 event per 100 ms batch
    calls = record_processed_events(scope, monkeypatch)

    scope.start_acquisition()
    process_events(qapp, 0.25)
    scope.stop_acquisition()
    seen = len(calls)
    process_events(qapp, 0.3)

    assert scope.is_acquiring is False
    assert not loader.replay_thread.isRunning()
    assert len(calls) == seen
    assert seen < loader.total_events


# --------------------------------------------------------------------------
# live list mode: events from the reader thread reach the GUI thread
# --------------------------------------------------------------------------


def test_event_bridge_delivers_on_gui_thread_in_chunks(qapp):
    from pixie16.ui.scope.event_bridge import EventBridge

    received = []
    bridge = EventBridge(
        lambda e: received.append((e, threading.get_ident())),
        max_pending=1000,
        max_per_drain=10,
    )
    bridge.start()

    worker = threading.Thread(target=lambda: [bridge.put(i) for i in range(100)])
    worker.start()
    worker.join()
    assert wait_until(qapp, lambda: len(received) == 100)

    assert [e for e, _ in received] == list(range(100))
    assert {t for _, t in received} == {threading.get_ident()}
    assert bridge.dropped == 0


def test_event_bridge_drops_oldest_when_gui_falls_behind(qapp):
    from pixie16.ui.scope.event_bridge import EventBridge

    received = []
    bridge = EventBridge(received.append, max_pending=50)
    bridge.start()
    bridge.put_many(range(200))  # no event loop in between: GUI is "busy"
    process_events(qapp)

    assert received == list(range(150, 200))
    assert bridge.dropped == 150


def test_event_bridge_discards_queued_events_on_stop(qapp):
    from pixie16.ui.scope.event_bridge import EventBridge

    received = []
    bridge = EventBridge(received.append)
    bridge.start()
    bridge.put_many(range(10))
    bridge.stop()
    bridge.put(99)  # late event from the reader thread
    process_events(qapp)
    assert received == []

    bridge.start()
    bridge.put(1)
    process_events(qapp)
    assert received == [1]


def test_event_bridge_turns_tables_into_hits(qapp):
    from pathlib import Path

    from pixie16.read import decode_files
    from pixie16.ui.scope.event_bridge import EventBridge
    from pixie16.ui.scope.hits import Hit

    table = decode_files(
        [Path(__file__).parent / "files" / "bin" / "split-all.bin"]
    ).table
    received = []
    bridge = EventBridge(received.append)
    bridge.start()
    bridge.put_table(table.slice(0, 0))  # nothing to queue
    bridge.put_table(table)
    process_events(qapp)

    assert all(isinstance(e, Hit) for e in received)
    assert [e.timestamp for e in received] == table["timestamp"].to_pylist()


def test_live_reader_callback_does_not_touch_widgets(scope, qapp, monkeypatch):
    from pathlib import Path

    from pixie16.read import decode_files

    table = decode_files(
        [Path(__file__).parent / "files" / "bin" / "split-all.bin"]
    ).table
    calls = record_processed_events(scope, monkeypatch)

    scope.start_acquisition()
    callbacks = list(scope.live_reader.table_callbacks)
    assert callbacks

    def reader_thread():
        for _ in range(20):
            for callback in callbacks:
                callback(table.slice(0, 1))

    worker = threading.Thread(target=reader_thread)
    worker.start()
    worker.join()
    assert calls == []  # nothing ran in the reader thread

    assert wait_until(qapp, lambda: len(calls) == 20)
    assert {t for _, t in calls} == {threading.get_ident()}

    scope.stop_acquisition()
    for callback in callbacks:
        callback(table.slice(0, 1))
    process_events(qapp)
    assert len(calls) == 20


# --------------------------------------------------------------------------
# auto-save
# --------------------------------------------------------------------------


def test_auto_save_follows_mode_switch(scope):
    sources = scope.auto_save_service.data_sources
    assert sources["traces"] is scope.spectrum_tab

    scope.mode_combo.setCurrentText("MCA Mode")
    assert set(sources) == {"mca_spectrum"}
    assert sources["mca_spectrum"] is scope.spectrum_tab

    scope.mode_combo.setCurrentText("List Mode")
    assert "mca_spectrum" not in sources
    assert sources["traces"] is scope.spectrum_tab


# --------------------------------------------------------------------------
# memory guard
# --------------------------------------------------------------------------


def test_memory_guard_clears_once_and_tells_the_user(scope, monkeypatch):
    class FakeProcess:
        rss = 5000 * 1024 * 1024

        def memory_info(self):
            return self

    monkeypatch.setattr(app_module.psutil, "Process", FakeProcess)
    cleared = []
    monkeypatch.setattr(scope, "clear_all_buffers", lambda: cleared.append(1))

    for _ in range(5):
        scope.update_status()

    assert len(cleared) == 1
    assert "Memory" in scope.statusBar().currentMessage()

    # Re-armed once memory use has dropped again
    FakeProcess.rss = 10 * 1024 * 1024
    scope.update_status()
    FakeProcess.rss = 5000 * 1024 * 1024
    scope.update_status()
    assert len(cleared) == 2


# --------------------------------------------------------------------------
# shutdown
# --------------------------------------------------------------------------


def assert_fully_stopped(scope):
    assert scope.is_acquiring is False
    for name in ("data_timer", "acquisition_timer", "status_timer", "_apply_timer"):
        timer = getattr(scope, name, None)
        assert timer is None or not timer.isActive(), name
    assert scope.pixie_hw.hw_manager.state.is_running is False
    loader = scope.binary_loader
    for thread in (loader.replay_thread, loader.loading_thread):
        assert thread is None or not thread.isRunning()


def test_shutdown_signal_stops_mca_acquisition(scope, qapp):
    scope.mode_combo.setCurrentText("MCA Mode")
    scope.start_acquisition()
    assert scope.is_acquiring
    assert scope.acquisition_timer.isActive()
    assert scope.pixie_hw.hw_manager.state.is_running

    # what SIGINT/SIGTERM do
    scope.shutdown_requested.emit()
    process_events(qapp)

    assert_fully_stopped(scope)


def test_close_stops_running_replay(scope, qapp):
    loader = load_binary_file(qapp, scope, BIN_FILE_LARGE)
    loader.rate_spin.setValue(10)
    scope.start_acquisition()
    assert loader.replay_thread.isRunning()

    scope.close()

    assert_fully_stopped(scope)


def test_close_waits_for_loading_thread(scope, qapp, monkeypatch):
    from pixie16.ui.scope import binary_loader as loader_module

    def slow_reader(files):
        time.sleep(0.3)
        return []

    monkeypatch.setattr(loader_module, "load_events", slow_reader)
    scope.binary_loader._start_background_loading(BIN_FILE)
    assert scope.binary_loader.loading_thread.isRunning()

    scope.close()

    assert_fully_stopped(scope)


# --------------------------------------------------------------------------
# presets and settings files
# --------------------------------------------------------------------------

DEFAULT_SETTINGS = os.path.join(
    os.path.dirname(__file__), "..", "src", "pixie16", "data", "default.json"
)


def test_preset_round_trip_goes_through_apply(scope, qapp, tmp_path):
    controls = scope.parameter_controls
    controls.parameter_widgets["TRIGGER_THRESHOLD"].setValue(1234)
    preset = controls.get_all_parameters()
    preset.update({"module": 0, "channel": 5, "timestamp": 0.0})
    path = tmp_path / "preset.json"
    path.write_text(json.dumps(preset))

    controls.parameter_widgets["TRIGGER_THRESHOLD"].setValue(10)
    controls.channel_spin.blockSignals(True)
    controls.channel_spin.setValue(2)
    controls.channel_spin.blockSignals(False)
    controls.apply_preset_file(str(path))

    assert controls.parameter_widgets["TRIGGER_THRESHOLD"].value() == 1234
    pending = {p[0]: p for p in scope._pending_params}
    assert pending["TRIGGER_THRESHOLD"] == ("TRIGGER_THRESHOLD", 1234, 0, 2)
    assert "timestamp" not in pending

    scope._apply_timer.stop()
    scope._execute_apply_batch()
    assert "Applied" in scope.info_bar.text()
    assert scope.is_acquiring is False


def test_widgets_find_app_data_directory(scope):
    from pixie16.ui.scope.data_manager import find_data_storage_manager

    assert (
        find_data_storage_manager(scope.parameter_controls)
        is scope.data_storage_manager
    )
    assert (
        find_data_storage_manager(scope.spectrum_tab.coincidence_tab)
        is scope.data_storage_manager
    )


def test_defaults_fill_panel_without_touching_cache(scope):
    before = scope.pixie_hw.get_all_parameters(0, 0)
    scope.parameter_controls.parameter_widgets["TRIGGER_THRESHOLD"].setValue(1)

    scope.load_default_settings()

    widget = scope.parameter_controls.parameter_widgets["TRIGGER_THRESHOLD"]
    assert widget.value() != 1
    assert scope.pixie_hw.get_all_parameters(0, 0) == before
    assert "not written to hardware" in scope.info_bar.text()


def test_settings_file_in_dummy_mode_says_values_only(scope):
    scope.load_settings_from_file(DEFAULT_SETTINGS)
    assert "values only" in scope.info_bar.text()
    assert scope.is_acquiring is False


# --------------------------------------------------------------------------
# SDK error visibility
# --------------------------------------------------------------------------


def test_sdk_errors_are_shown_in_status_bar(make_scope, qapp, monkeypatch):
    import pixie16

    handlers = []
    monkeypatch.setattr(
        pixie16.SDK, "add_error_handler", handlers.append, raising=False
    )
    monkeypatch.setattr(
        pixie16.SDK, "remove_error_handler", handlers.remove, raising=False
    )

    scope = make_scope()
    assert len(handlers) == 1

    # check_return_code may call the handler from any thread
    worker = threading.Thread(target=handlers[0], args=("PixieBootModule failed",))
    worker.start()
    worker.join()
    assert wait_until(
        qapp, lambda: "PixieBootModule failed" in scope.statusBar().currentMessage()
    )

    scope.close()
    assert handlers == []


def test_scope_starts_without_sdk_error_handler_support(make_scope, monkeypatch):
    import pixie16

    monkeypatch.delattr(pixie16.SDK, "add_error_handler", raising=False)
    scope = make_scope()
    assert scope._sdk_error_handler is None


def test_display_shows_all_events_after_fast_replay(make_scope, qapp):
    """A replay that ends before the first plot refresh must still be
    drawn: stopping the live updates does one final refresh."""
    scope = make_scope(channels=(9, 10))  # the channels in BIN_FILE
    loader = load_binary_file(qapp, scope, BIN_FILE)
    loader.rate_spin.setValue(100000)

    scope.start_acquisition()
    assert wait_until(qapp, lambda: not scope.is_acquiring, timeout=10)

    histogram = scope.spectrum_tab.histogram_tab
    plotted = 0
    for item in histogram.plot_items.values():
        counts = item.getData()[1]
        if counts is not None:
            plotted += int(sum(counts))
    assert plotted == loader.total_events


def test_tab_switch_after_replay_draws_traces(make_scope, qapp):
    """After acquisition ends no timer runs, so switching to a tab must
    draw it once instead of leaving the cleared plot empty."""
    scope = make_scope(channels=(9,))  # split-all.bin: channel 9 with traces
    loader = load_binary_file(qapp, scope, os.path.join(BIN_DIR, "split-all.bin"))
    loader.rate_spin.setValue(100000)
    scope.start_acquisition()
    assert wait_until(qapp, lambda: not scope.is_acquiring, timeout=10)

    plotter = scope.spectrum_tab
    tabs = plotter.tab_widget
    names = [tabs.tabText(i) for i in range(tabs.count())]
    tabs.setCurrentIndex(names.index("Raw Traces"))
    process_events(qapp, 0.1)

    x, y = plotter.raw_curves[9].getData()
    assert y is not None and len(y) > 0


def test_raw_traces_axis_is_in_adc_counts(scope):
    """The raw traces are plotted as ADC values, not volts."""
    label = scope.spectrum_tab.raw_plot_widget.getAxis("left").labelText
    assert label == "Amplitude (ADC counts)"


@pytest.mark.parametrize("header_length", [4, 14, 16, 18])
def test_binary_validation_accepts_all_header_lengths(tmp_path, header_length):
    """Headers with energy sums and QDC sums (16/18 words) are valid files."""
    import struct

    from pixie16.ui.scope.binary_loader import BinaryFileLoader

    event_length = header_length
    w0 = (event_length << 17) | (header_length << 12) | (2 << 4) | 3
    words = [w0, 0, 0, 1234] + [0] * (header_length - 4)
    path = tmp_path / "events.bin"
    path.write_bytes(struct.pack(f"<{len(words)}I", *words))
    assert BinaryFileLoader._validate_binary_file(str(path)) is None


def test_failed_settings_load_restarts_running_acquisition(scope, monkeypatch):
    """A run stopped to load a settings file is restarted even on error."""

    def broken(file_path):
        raise ValueError("bad settings file")

    monkeypatch.setattr(scope.pixie_hw, "apply_settings_file", broken)
    scope.start_acquisition()
    assert scope.is_acquiring is True

    scope.load_settings_from_file(DEFAULT_SETTINGS)

    assert scope.is_acquiring is True
    scope.stop_acquisition()


def test_energy_filter_overlay_is_computed(scope):
    """The energy filter overlay is returned at the raw sample rate."""
    import numpy as np

    plotter = scope.spectrum_tab
    n = 2000
    t = np.arange(n)
    rise = 800
    trace = 100 + np.where(t >= rise, 1000 * np.exp(-(t - rise) / 5000.0), 0.0)
    trace = trace.astype(np.uint16)
    channel = plotter.channels[0]

    signal = plotter.compute_hardware_traces("energy_filter", trace, channel)

    assert signal is not None
    assert len(signal) == n
    # The trapezoid (rise L, gap G, in 2**R*5 raw samples per step) is
    # aligned with the trace: it peaks on its flat top, right after the
    # pulse rises. The first 2L+G-1 steps cannot be calculated (NaN).
    params = plotter.hardware_params
    step = 2 ** params["energy_R"] * 5
    L, G = params["energy_L"], params["energy_G"]
    flat_end = rise + (L + G) * step
    assert np.all(np.isnan(signal[: (2 * L + G - 1) * step]))
    assert np.nanmax(signal) > 0
    assert rise < np.nanargmax(signal) <= flat_end
    assert not hasattr(plotter, "verify_energy_calculation")


def test_fast_trigger_and_cfd_overlays_are_aligned(scope):
    """The fast filter and the CFD have the trace length and line up with it."""
    import numpy as np

    plotter = scope.spectrum_tab
    n = 2000
    t = np.arange(n)
    rise = 800
    trace = 100 + np.where(t >= rise, 1000 * np.exp(-(t - rise) / 5000.0), 0.0)
    trace = trace.astype(np.uint16)
    channel = plotter.channels[0]
    L = plotter.hardware_params["fast_L"]
    G = plotter.hardware_params["fast_G"]

    fast = plotter.compute_hardware_traces("fast_trigger", trace, channel)
    assert len(fast) == n
    assert np.all(np.isnan(fast[: (2 * L + G - 1) * 5]))
    # the causal filter starts to rise in the FPGA cycle of the pulse
    assert np.nanmax(fast[:rise]) == 0
    assert fast[rise] > 0

    _, trigger = plotter._fast_trigger(trace.astype(np.int64))
    assert rise <= trigger <= rise + 5 * L

    cfd = plotter.compute_hardware_traces("cfd", trace, channel)
    assert len(cfd) == n
    assert np.all(np.isnan(cfd[:10]))
    assert np.nanmax(np.abs(cfd[: rise - 2])) == 0


def test_cfd_uses_firmware_parameters(scope, monkeypatch):
    """The CFD of the scope uses w, B, D, L of the firmware, not CFDDelay."""
    import numpy as np

    import pixie16.analyze
    from pixie16.ui.scope import traces_plotter

    plotter = scope.spectrum_tab
    plotter.hardware_params["CFD_delay"] = 3
    plotter.hardware_params["fast_threshold"] = 20
    calls = []

    def fake_CFD(traces, **kwargs):
        calls.append(kwargs)
        return np.zeros_like(traces, dtype=float), [None], None, [0]

    monkeypatch.setattr(traces_plotter, "calculate_CFD", fake_CFD)
    trace = np.full(500, 100, dtype=np.uint16)
    plotter.compute_hardware_traces("cfd", trace, plotter.channels[0])
    assert len(calls) == 1
    for name, value in pixie16.analyze.CFD_PARAMETERS_500MHZ.items():
        assert calls[0][name] == value
    # FastThresh / FastLength = 5 * TRIGGER_THRESHOLD
    assert calls[0]["FF_threshold"] == 100


def test_peak_sample_follows_energy_filter(scope):
    import pixie16.analyze

    app = scope
    plotter = app.spectrum_tab
    app._sync_parameter_to_plotter("SLOW_FILTER_RANGE", 2, plotter.channels[0])
    app._sync_parameter_to_plotter("ENERGY_FLATTOP", 0.2, plotter.channels[0])
    hp = plotter.hardware_params
    assert hp["energy_G"] == 5  # 0.2 µs = 20 FPGA cycles = 5 steps of 4
    assert hp["energy_P"] == pixie16.analyze.default_peak_sample(
        hp["energy_L"] + hp["energy_G"], 2
    )


def _settings_module(slow_length=10, slow_gap=5, sfr=1, peak_sample=None):
    channel = {"SlowLength": [slow_length], "SlowGap": [slow_gap]}
    if peak_sample is not None:
        channel["PeakSample"] = [peak_sample]
        channel["PeakSep"] = [slow_length + slow_gap]
    return {
        "channel": {"input": channel},
        "module": {"input": {"SlowFilterRange": sfr}},
    }


@pytest.mark.parametrize("reverse", [False, True])
def test_energy_filter_from_settings_file(scope, reverse):
    """SlowLength and SlowGap are decimated steps (2**SlowFilterRange cycles)."""
    from pixie16.ui.scope.hardware_manager import settings_to_channel_parameters

    plotter = scope.spectrum_tab
    (params,) = settings_to_channel_parameters(_settings_module())
    assert params["SLOW_FILTER_RANGE"] == 1
    items = list(params.items())
    for name, value in reversed(items) if reverse else items:
        scope._sync_parameter_to_plotter(name, value, plotter.channels[0])
    hp = plotter.hardware_params
    # the old conversion (µs / 0.01) gave 20 and 10
    assert (hp["energy_L"], hp["energy_G"], hp["energy_R"]) == (10, 5, 1)
    assert hp["energy_P"] == 12  # PeakSep - 3 for SlowFilterRange 1


@pytest.mark.parametrize("reverse", [False, True])
def test_peak_sample_from_settings_file(scope, reverse):
    from pixie16.ui.scope.hardware_manager import settings_to_channel_parameters

    plotter = scope.spectrum_tab
    (params,) = settings_to_channel_parameters(_settings_module(peak_sample=9))
    items = list(params.items())
    for name, value in reversed(items) if reverse else items:
        scope._sync_parameter_to_plotter(name, value, plotter.channels[0])
    assert plotter.hardware_params["energy_P"] == 9
    # a different filter gets the PeakSample of the SDK
    scope._sync_parameter_to_plotter("ENERGY_FLATTOP", 0.2, plotter.channels[0])
    assert plotter.hardware_params["energy_P"] == 10 + 10 - 3


def test_energy_filter_from_microseconds(scope):
    plotter = scope.spectrum_tab
    for name, value in [
        ("ENERGY_RISETIME", 0.2),
        ("ENERGY_FLATTOP", 0.1),
        ("SLOW_FILTER_RANGE", 1),
    ]:
        scope._sync_parameter_to_plotter(name, value, plotter.channels[0])
    hp = plotter.hardware_params
    assert (hp["energy_L"], hp["energy_G"], hp["energy_R"]) == (10, 5, 1)
    # SlowFilterRange 2: SlowLength = round(0.2 µs * 100 MHz / 4)
    scope._sync_parameter_to_plotter("SLOW_FILTER_RANGE", 2, plotter.channels[0])
    assert (hp["energy_L"], hp["energy_G"]) == (5, 2)
    # ENERGY_L/ENERGY_G are SlowLength and SlowGap
    scope._sync_parameter_to_plotter("ENERGY_L", 7, plotter.channels[0])
    assert hp["energy_L"] == 7


def test_trigger_filter_from_microseconds(scope):
    plotter = scope.spectrum_tab
    scope._sync_parameter_to_plotter("TRIGGER_RISETIME", 0.1, plotter.channels[0])
    scope._sync_parameter_to_plotter("TRIGGER_FLATTOP", 0.02, plotter.channels[0])
    assert plotter.hardware_params["fast_L"] == 10
    assert plotter.hardware_params["fast_G"] == 2


def test_panel_keeps_energy_times_and_steps_in_step(scope):
    controls = scope.parameter_controls
    widgets = controls.parameter_widgets
    controls.set_all_parameters({"SLOW_FILTER_RANGE": 1, "ENERGY_RISETIME": 0.2})
    assert widgets["ENERGY_L"].value() == 10
    widgets["ENERGY_G"].setValue(5)
    assert widgets["ENERGY_FLATTOP"].value() == pytest.approx(0.1)
    # the limits follow SlowFilterRange: (127 - 3) steps of 2**3 cycles
    controls.set_all_parameters({"SLOW_FILTER_RANGE": 3})
    assert widgets["ENERGY_RISETIME"].maximum() == pytest.approx(124 * 8 / 100)
    # SlowLength and SlowGap stay, the times change (as in the SDK)
    assert widgets["ENERGY_L"].value() == 10
    assert widgets["ENERGY_RISETIME"].value() == pytest.approx(0.8)


def test_panel_threshold_limit_follows_fast_length(scope):
    controls = scope.parameter_controls
    controls.parameter_widgets["TRIGGER_RISETIME"].setValue(0.1)
    # FastThresh = TRIGGER_THRESHOLD * 10 * 5 must stay below 65535
    assert controls.parameter_widgets["TRIGGER_THRESHOLD"].maximum() == 1310


def test_live_reader_error_stops_acquisition_and_is_shown(scope, qapp):
    """Corrupt live data stops the run and shows the error in the status bar."""
    import numpy as np

    scope.start_acquisition()
    assert scope.is_acquiring is True
    reader = scope.live_reader

    # A header with event length 0 cannot be decoded
    corrupt = np.zeros(20, dtype=np.uint32)
    corrupt[0] = 4 << 12
    reader.add_data(corrupt)

    assert wait_until(qapp, lambda: not scope.is_acquiring)
    message = scope.statusBar().currentMessage()
    assert "Acquisition stopped" in message
    assert "Corrupt data" in message


def test_calculated_energy_mode_records_events(scope, capsys):
    """The experimental calculated-energy histogram mode records a pulse."""
    import numpy as np

    plotter = scope.spectrum_tab
    histogram = plotter.histogram_tab
    histogram.energy_source_combo.setCurrentText("Calculated from traces")
    assert histogram.use_calculated_energy
    assert "experimental" in histogram.energy_source_combo.toolTip().lower()

    channel = plotter.channels[0]
    t = np.arange(2000)
    rise = 200
    trace = 100 + np.where(t >= rise, 100 * np.exp(-(t - rise) / 5000.0), 0.0)
    trace = trace.astype(np.uint16)

    before = len(histogram.energy_data[channel])
    histogram.add_trace_for_energy_calculation(channel, trace, plotter.hardware_params)

    assert "Error calculating energy" not in capsys.readouterr().out
    assert len(histogram.energy_data[channel]) == before + 1
