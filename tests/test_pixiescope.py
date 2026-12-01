"""Headless tests for the pixie16-scope application.

These run the real PixieScopeApp in dummy mode on the offscreen Qt
platform; no hardware or XIA SDK is needed.
"""

import os
import signal
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

pytest.importorskip("PyQt6")
pytest.importorskip("pyqtgraph")

from PyQt6.QtCore import QThread  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

from pixie16.ui.scope import app as app_module  # noqa: E402
from pixie16.ui.scope.data_manager import DataSettingsManager  # noqa: E402

BIN_DIR = os.path.join(os.path.dirname(__file__), "files", "bin")
BIN_FILE = os.path.join(BIN_DIR, "pixie16_binary_data-00.bin")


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
def make_scope(qapp, tmp_path, monkeypatch):
    """Factory for dummy-mode scopes that are always closed afterwards."""
    # Keep auto-save output and QSettings out of the user's directories
    monkeypatch.setattr(
        app_module,
        "DataSettingsManager",
        lambda: DataSettingsManager({"data_directory": str(tmp_path)}),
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
