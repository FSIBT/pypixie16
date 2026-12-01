"""Offscreen tests for the binary browser (pixie16-binary-browser)."""

import os
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

from PyQt6.QtWidgets import QApplication  # noqa: E402

from pixie16.ui.binary_browser.app import BinaryApp  # noqa: E402

FILES = Path(__file__).parent.parent / "files" / "bin"
SINGLE_CHANNEL = FILES / "pixie16-data-01.bin"  # channel 0 only, with traces
TWO_CHANNELS = FILES / "pixie16_binary_data-00.bin"  # channels 9 and 10, no traces


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    yield app


@pytest.fixture
def browser(qapp):
    window = BinaryApp(app=qapp)
    yield window
    window.close()
    window.deleteLater()


def test_start(browser):
    assert browser.channels == []
