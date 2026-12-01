"""Tests for pixie16.cli.change_setting (no hardware needed)."""

from unittest import mock

import pytest

from pixie16.cli import change_setting


def test_list(capsys):
    change_setting.main(["list"])
    names = capsys.readouterr().out.split()
    assert "PeakSample" in names
    assert "VetoStretch" in names


def test_parse_channels():
    assert change_setting.parse_channels("3") == [3]
    assert change_setting.parse_channels("0-3") == [0, 1, 2, 3]


def test_invalid_name(capsys, tmp_path):
    settingfile = tmp_path / "s.json"
    settingfile.write_text("[]")
    with pytest.raises(SystemExit) as e:
        change_setting.main(["read", "NoSuchSetting", "0", str(settingfile)])
    assert e.value.code == 1
    assert "not a valid setting name" in capsys.readouterr().out


def test_set_uses_current_api(tmp_path, monkeypatch):
    settingfile = tmp_path / "s.json"
    settingfile.write_text("[]")
    fake_control = mock.MagicMock()
    monkeypatch.setattr("pixie16.control", fake_control)
    monkeypatch.setattr(change_setting, "setting_names", lambda: ["PeakSample"])

    # no <outfile>: this used to crash with Path(None)
    change_setting.main(
        ["set", "--slots", "2,3", "PeakSample", "12", "1", "4-5", str(settingfile)]
    )

    fake_control.init_and_boot.assert_called_once_with(modules=[2, 3])
    fake_control.write_settings_from_file.assert_called_once_with(settingfile)
    fake_control.change_raw_setting_from_dict.assert_called_once_with(
        {"channels": [(1, 4), (1, 5)], "PeakSample": 12}
    )
    fake_control.save_settings_to_json.assert_not_called()
    fake_control.exit_system.assert_called_once()
