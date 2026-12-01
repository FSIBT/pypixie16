"""Offscreen tests for the coincidence visualizer (pixie16-coincidence)."""

import os
import sys
from pathlib import Path
from types import SimpleNamespace

import matplotlib

matplotlib.use("Agg")

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from matplotlib import pyplot as plt  # noqa: E402
import pytest  # noqa: E402

from PyQt6.QtWidgets import QApplication  # noqa: E402

from pixie16.ui.coincidence.app import CoincidenceApp  # noqa: E402

SETTINGS = Path(__file__).parent.parent / "files" / "json" / "settings_file.json"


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
def coincidence(qapp, qt_exceptions):
    window = CoincidenceApp(app=qapp)
    yield window
    window.close()
    window.deleteLater()
    plt.close("all")


def set_values(plot, i, **values):
    plot.channel_widgets[i].vstack.value = values
    plot.update()


def test_start(coincidence):
    assert coincidence.data.channels == [0, 1, 2]


def test_large_validation_delay(coincidence):
    """Position + validation delay beyond the plotted range must not raise."""
    plot = coincidence.data
    plot.position[0] = 190
    set_values(plot, 0, **{"Validation Delay": 50})
    assert plot.validation_delay[0] == 50
    # the delayed trigger is outside of the plot
    assert plot.delayed_FT[0].sum() == 0


def test_large_trigger_values(coincidence):
    """The input widgets allow values much larger than the plotted range."""
    plot = coincidence.data
    set_values(
        plot,
        1,
        **{
            "Trigger Delay": 500_000,
            "Trigger Stretch": 500_000,
            "Validation Delay": 500_000,
            "Validation Stretch": 500_000,
        },
    )
    assert plot.window[1].sum() == 0


def key_event(plot, i, key):
    down, up = plot.plot_area.FT_yrange[i]
    return SimpleNamespace(key=key, xdata=10.0, ydata=(down + up) / 2)


def test_onkey_clamps_position(coincidence):
    plot = coincidence.data
    plot.position[0] = plot.maximum - 1
    plot.onkey(key_event(plot, 0, "right"))
    assert plot.position[0] == plot.maximum - 1
    plot.position[0] = 0
    plot.onkey(key_event(plot, 0, "left"))
    assert plot.position[0] == 0


def test_onclick_clamps_position(coincidence):
    plot = coincidence.data
    event = key_event(plot, 0, None)
    event.xdata = plot.maximum + 0.5
    plot.onclick(event)
    assert plot.position[0] == plot.maximum - 1


def test_load_settings(coincidence):
    coincidence.open_file(SETTINGS)
    plot = coincidence.data
    # MultiplicityMaskL is set for channels 4, 5 and 9 and involves those
    assert plot.channels == [4, 5, 9]
    assert plot.multiplicity == [528, 544, 560]
    widget_values = [box.vstack.value for box in plot.channel_widgets]
    assert [v["Trigger Delay"] for v in widget_values] == [1, 2, 6]
    assert [v["Validation Stretch"] for v in widget_values] == [9, 9, 16]
    # the loaded values are used for the plot, not only shown in the widgets
    assert plot.trigger_delay == [1, 2, 6]
    assert plot.trigger_stretch == [1, 1, 6]
    assert plot.validation_delay == [14, 15, 23]
    assert plot.validation_stretch == [9, 9, 16]
