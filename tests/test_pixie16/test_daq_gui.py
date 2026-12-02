"""Offscreen tests for the data acquisition GUI (pixie16-daq)."""

import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

from pixie16.ui.DataAcquisition import DataAcquisition  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


def pump(qapp, condition, timeout=20):
    deadline = time.time() + timeout
    while time.time() < deadline:
        qapp.processEvents()
        if condition():
            return True
        time.sleep(0.02)
    return condition()


@pytest.fixture
def daq(qapp, monkeypatch):
    popups = []
    monkeypatch.setattr(
        DataAcquisition,
        "error_popup",
        lambda self, title, message: popups.append(title),
    )
    window = DataAcquisition(qapp)  # as pixie16-daq does: connects DummyData
    window.popups = popups
    yield window
    window.timer.stop()
    window.pipeline.quit(timeout=10)
    window.close()


def test_dummy_run_finishes_and_resets_the_ui(daq, qapp):
    finished = []
    daq.run_finished.connect(lambda: finished.append(True))
    daq.run_time_input.setText("2s")

    daq.start_run()
    assert not daq.start_button.isEnabled()
    assert daq.progress_bar.maximum() == 2

    assert pump(qapp, lambda: daq.start_button.isEnabled())
    assert finished == [True]
    assert daq.popups == []
    reports = daq.pipeline.reports
    assert set(reports) == {"DummyData", "ConvertToEvents", "PickSingleModule"}


def test_minutes_are_accepted(daq):
    daq.run_time_input.setText("1m")
    daq.set_runtime()
    assert daq.local_settings.runtime == 60
    assert daq.popups == []


def test_bad_runtime_shows_an_error_and_does_not_start(daq):
    daq.run_time_input.setText("one minute")
    daq.start_run()
    assert daq.popups == ["Wrong time format"]
    assert daq.start_button.isEnabled()


def test_activity_uses_the_task_heartbeat(daq):
    assert daq.format_value("activity", time.time()) == ("🟢", "green")
    assert daq.format_value("activity", time.time() - 30) == ("🟡", "yellow")
    assert daq.format_value("activity", time.time() - 120) == ("⚪", "gray")
    assert daq.format_value("activity", None) == ("⚪", "gray")


def test_subclass_keeps_its_modes(qapp):
    class Custom(DataAcquisition):
        def __init__(self, app):
            self.modes = ["A", "B"]
            super().__init__(app, init_modes=False)

    window = Custom(qapp)
    try:
        assert window.modes == ["A", "B"]
        assert window.parse_runtime("90m") == 5400
    finally:
        window.timer.stop()
        window.pipeline.quit(timeout=10)
        window.close()
