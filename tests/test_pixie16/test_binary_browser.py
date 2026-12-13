"""Offscreen tests for the binary browser (pixie16-binary-browser)."""

import os
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from matplotlib import pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pytest  # noqa: E402

from PyQt6.QtWidgets import QApplication  # noqa: E402

from pixie16.analyze import convert_trace_to_FPGA  # noqa: E402
from pixie16.ui.binary_browser.app import BinaryApp  # noqa: E402

FILES = Path(__file__).parent.parent / "files" / "bin"
SINGLE_CHANNEL = FILES / "split-01.bin"  # channel 9 only, with traces
TWO_CHANNELS = FILES / "pixie16_binary_data-00.bin"  # channels 9 and 10, no traces


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    yield app


@pytest.fixture
def qt_exceptions(monkeypatch):
    """Collect exceptions raised in Qt slots (PyQt passes them to sys.excepthook)."""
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


def test_start(browser):
    assert browser.channels == []


def test_load_single_channel_file(browser):
    browser.open_file(SINGLE_CHANNEL)
    assert browser.channels == [9]
    # fast trigger tab analysed the traces of channel 9
    assert browser.fasttrigger.data_FPGA.shape[0] > 1
    # MCA and trace tabs work with a single channel
    browser.tab_change(2)
    assert len(browser.mca.fig.axes) == 1
    browser.dataview.selectRow(0)
    browser.tab_change(1)
    assert len(browser.traces.fig.axes) == 1


def test_load_second_file_resets_channel_buttons(browser):
    browser.open_file(SINGLE_CHANNEL)
    browser.open_file(TWO_CHANNELS)
    assert browser.channels == [9, 10]
    assert sorted(browser.selected_channels) == [9, 10]
    # one button per channel plus "All"
    assert len(browser.channel_select.channels) == 3
    # toggling a channel works with the new buttons
    button = browser.channel_select.channels[1]
    button.click()
    assert browser.selected_channels == [9]
    button.click()
    assert sorted(browser.selected_channels) == [9, 10]


def test_load_second_file_resets_channel_combobox(browser):
    browser.open_file(SINGLE_CHANNEL)
    browser.open_file(TWO_CHANNELS)
    combobox = browser.fasttrigger.channels
    assert [combobox.itemText(i) for i in range(combobox.count())] == ["9", "10"]


def test_load_second_file_updates_mca(browser):
    browser.open_file(SINGLE_CHANNEL)
    browser.tab_change(2)
    assert len(browser.mca.fig.axes) == 1
    browser.open_file(TWO_CHANNELS)
    browser.tab_change(2)
    assert len(browser.mca.fig.axes) == 2


def test_click_all_does_not_alias_channels(browser):
    browser.open_file(TWO_CHANNELS)
    all_button = browser.channel_select.channels[-1]
    all_button.click()  # off
    assert browser.selected_channels == []
    all_button.click()  # on
    assert sorted(browser.selected_channels) == [9, 10]
    browser.channel_select.channels[0].click()  # hide channel 9
    assert browser.selected_channels == [10]
    assert browser.channels == [9, 10]


def test_failed_fast_trigger_clears_triggers(browser):
    browser.open_file(SINGLE_CHANNEL)
    ft = browser.fasttrigger
    assert any(len(t) for t in ft.triggers_fpga)

    # step right at the start of the trace: the trigger is too early to
    # estimate the noise level and the validation fails
    L = ft.ft.value["L (FPGA units)"]
    G = ft.ft.value["G (FPGA units)"]
    raw = np.full((3, 1000), 100, dtype=np.int64)
    raw[:, (2 * L + G) * 5 :] += 1000
    ft.raw_data = raw
    ft.data_FPGA = convert_trace_to_FPGA(raw)
    ft.update_fasttrigger()

    assert ft.fast_plot.axes.get_title() == "Fast Trigger: cannot calculate noise level"
    assert len(ft.triggers_fpga) == 3
    assert all(len(t) == 0 for t in ft.triggers_fpga)
    assert np.all(ft.energy_values == 0)


def _load_make_event_words():
    """Load the synthetic event encoder from the read tests' helpers."""
    import importlib.util

    path = Path(__file__).parent / "test_read" / "listmode_helpers.py"
    spec = importlib.util.spec_from_file_location("_listmode_helpers", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.make_event_words


def test_traces_with_different_lengths(browser, tmp_path):
    """Traces of one channel can differ in length (e.g. after a settings
    change); the Fast Trigger tab crops them to the shortest one."""
    make_event_words = _load_make_event_words()
    t = np.arange(200)
    events = []
    for i in range(4):
        amplitude = 1000 + 500 * i
        pulse = 1000 + amplitude * np.exp(-(t - 100) / 50.0) * (t >= 100)
        trace = pulse.astype(np.uint16)[: 200 - 20 * (i % 2)]
        events.append(make_event_words(0, 2, 0, amplitude, 10 * (i + 1), trace=trace))
    datafile = tmp_path / "mixed-trace-lengths.bin"
    np.concatenate(events).astype("<u4").tofile(datafile)

    browser.open_file(datafile)
    assert browser.channels == [0]
    raw = browser.fasttrigger.raw_data
    assert raw.ndim == 2
    assert raw.shape == (4, 180)


def test_table_columns_follow_the_data(browser):
    from PyQt6.QtCore import Qt

    browser.open_file(SINGLE_CHANNEL)
    model = browser.model
    assert model.header == list(browser.data.columns)
    assert "trace" in model.header and "Esum_trailing" in model.header
    for column in range(model.columnCount(None)):
        index = model.index(0, column)
        model.data(index, Qt.ItemDataRole.DisplayRole)
        model.data(index, Qt.ItemDataRole.DecorationRole)

    browser.open_file(TWO_CHANNELS)
    assert "trace" not in browser.model.header
    assert "Esum_trailing" not in browser.model.header
