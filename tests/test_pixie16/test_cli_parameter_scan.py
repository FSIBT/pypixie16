"""Tests for pixie16.cli.parameter_scan (no hardware needed)."""

from unittest import mock

import pytest

import pixie16
from pixie16.cli import parameter_scan


@pytest.fixture
def fake_control(monkeypatch, tmp_path):
    control = mock.MagicMock()
    control.module_list = [2, 3]
    monkeypatch.setattr(pixie16, "control", control)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "settings.json").write_text("[]")
    return control


def test_list_parameters(capsys):
    parameter_scan.main(["--list-parameters"])
    out = capsys.readouterr().out
    assert "TRIGGER_THRESHOLD" in out
    assert "[ADC units]" in out


def test_scan_1d_uses_current_api(fake_control, monkeypatch):
    scan_1d = mock.Mock()
    monkeypatch.setattr(pixie16.scan, "parameter_scan_1d", scan_1d)

    parameter_scan.main(
        ["--slots", "2,3", "settings.json", "TAU", "1", "4", "10", "30", "10"]
    )

    fake_control.init_and_boot.assert_called_once_with(modules=[2, 3])
    fake_control.write_settings_from_file.assert_called_once()
    assert fake_control.set_run_time.call_count == 2
    parameter = scan_1d.call_args.args[0]
    assert (parameter.name, parameter.module, parameter.channel) == ("TAU", 1, 4)
    fake_control.save_settings_to_json.assert_called_once()
    fake_control.save_stats_to_json.assert_called_once()
    fake_control.exit_system.assert_called_once()


def test_scan_2d(fake_control, monkeypatch):
    scan_2d = mock.Mock()
    monkeypatch.setattr(pixie16.scan, "parameter_scan_2d", scan_2d)

    parameter_scan.main(
        ["settings.json", "TAU", "0", "0", "10", "30", "10"]
        + ["EMIN", "0", "0", "0", "20", "10"]
    )

    fake_control.init_and_boot.assert_called_once_with(modules=[2])
    a, b = scan_2d.call_args.args
    assert (a.name, b.name) == ("TAU", "EMIN")


def test_unknown_parameter(fake_control, capsys):
    with pytest.raises(SystemExit) as e:
        parameter_scan.main(["settings.json", "NOPE", "0", "0", "0", "1", "1"])
    assert e.value.code == 1
    assert "NOPE" in capsys.readouterr().out
    fake_control.init_and_boot.assert_not_called()
