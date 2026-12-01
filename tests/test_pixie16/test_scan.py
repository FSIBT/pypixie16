"""Tests for pixie16.scan (no hardware needed)."""

from unittest import mock

import numpy as np
import pytest

from pixie16 import scan


def test_range():
    p = scan.ScanParameter("TRIGGER_RISETIME", 0, 1, 100, 200, 25)
    np.testing.assert_allclose(p.range(), [100, 125, 150, 175, 200])

    # steps that do not divide the range exactly still give an int count
    p = scan.ScanParameter("TRIGGER_RISETIME", 0, 1, 0, 1, 0.3)
    assert len(p.range()) == 4

    with pytest.raises(ValueError):
        scan.ScanParameter("TAU", 0, 0, 0, 10, 0).range()
    with pytest.raises(ValueError):
        scan.ScanParameter("TAU", 0, 0, 10, 0, 1).range()


def test_units():
    assert scan.is_time_parameter("TRIGGER_RISETIME")
    assert not scan.is_time_parameter("TRIGGER_THRESHOLD")
    assert not scan.is_time_parameter("EMIN")

    assert scan.to_pixie_value("TRACE_DELAY", 400) == pytest.approx(0.4)
    assert scan.from_pixie_value("TRACE_DELAY", 0.4) == pytest.approx(400)
    assert scan.to_pixie_value("TRIGGER_THRESHOLD", 400) == 400
    assert scan.to_pixie_value("EMIN", 10) == 10
    assert scan.from_pixie_value("VOFFSET", 0.1) == 0.1


def test_label():
    assert scan.ScanParameter("TAU", 1, 2, 0, 1, 1).label() == "M1-ch2 TAU [ns]"
    assert (
        scan.ScanParameter("TRIGGER_THRESHOLD", 0, 3, 0, 1, 1).label()
        == "M0-ch3 TRIGGER_THRESHOLD [ADC units]"
    )
    assert scan.ScanParameter("EMIN", 0, 3, 0, 1, 1).label() == "M0-ch3 EMIN"


def test_unknown_parameter_raises():
    p = scan.ScanParameter("NOPE", 0, 0, 0, 1, 1)
    with pytest.raises(ValueError, match="NOPE"):
        scan.parameter_scan_1d(p)
    with pytest.raises(ValueError, match="NOPE"):
        scan.parameter_scan_2d(scan.ScanParameter("TAU", 0, 0, 0, 1, 1), p)


@pytest.fixture
def fake_pixie(monkeypatch):
    control = mock.MagicMock()
    control.set_channel_parameter.side_effect = lambda name, value, m, c: np.array(
        value
    )
    control.check_run_status.return_value = False
    control.read_histograms.return_value = [np.ones(8)]
    monkeypatch.setattr(scan, "control", control)

    plt = mock.MagicMock()
    ax = mock.MagicMock()
    plt.subplots.return_value = (mock.MagicMock(), ax)
    monkeypatch.setattr(scan, "plt", plt)
    return control, ax


def test_parameter_scan_1d(fake_pixie):
    control, ax = fake_pixie
    threshold = scan.ScanParameter("TRIGGER_THRESHOLD", 1, 2, 100, 300, 100)

    X, Y = scan.parameter_scan_1d(threshold)

    # thresholds are not times: no ns -> μs conversion
    values = [c.args[1] for c in control.set_channel_parameter.call_args_list]
    assert values == [100, 200, 300]
    assert X == [100, 200, 300]
    assert Y == [8, 8, 8]
    control.read_histograms.assert_called_with([(1, 2)])
    ax.set_xlabel.assert_called_with("M1-ch2 TRIGGER_THRESHOLD [ADC units]")


def test_parameter_scan_2d(fake_pixie):
    control, ax = fake_pixie
    delay = scan.ScanParameter("TRACE_DELAY", 0, 1, 100, 200, 100)
    emin = scan.ScanParameter("EMIN", 0, 4, 0, 20, 10)

    X, Y, Z = scan.parameter_scan_2d(delay, emin)

    values = [c.args[:2] for c in control.set_channel_parameter.call_args_list]
    assert ("TRACE_DELAY", pytest.approx(0.1)) in values
    assert ("EMIN", 20) in values
    assert X[0] == pytest.approx(100)
    assert Z.shape == (2, 3)
    assert (Z == 8).all()
    control.read_histograms.assert_called_with([(0, 4)])
    ax.set_xlabel.assert_called_with("M0-ch1 TRACE_DELAY [ns]")
    ax.set_ylabel.assert_called_with("M0-ch4 EMIN")
