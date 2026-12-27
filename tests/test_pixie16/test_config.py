"""Tests for pixie16.config (no config file or hardware needed)."""

import configparser
import os
from unittest import mock

import pytest

from pixie16 import config


@pytest.fixture
def ini(monkeypatch):
    parser = configparser.ConfigParser()
    monkeypatch.setattr(config, "config", parser)
    monkeypatch.setattr(config, "_dll_directories", {})
    return parser


def test_get_sdk_not_configured(ini, capsys):
    assert config.get_sdk() is None
    assert "No sdk found" in capsys.readouterr().out


def test_get_sdk_not_configured_quiet(ini, capsys):
    assert config.get_sdk(verbose=False) is None
    assert capsys.readouterr().out == ""


def test_get_sdk_prepends_path_with_pathsep(ini, monkeypatch, tmp_path):
    sdk = tmp_path / "lib" / "libPixieSDK.so"
    ini.read_dict({"Libraries": {"sdk": str(sdk)}})
    monkeypatch.setenv("PATH", f"/usr/bin{os.pathsep}/bin")
    add_dll_directory = mock.Mock()
    monkeypatch.setattr(os, "add_dll_directory", add_dll_directory, raising=False)

    assert config.get_sdk() == str(sdk)
    # second call must not add the directory again
    assert config.get_sdk() == str(sdk)

    assert os.environ["PATH"].split(os.pathsep) == [
        str(sdk.parent),
        "/usr/bin",
        "/bin",
    ]
    add_dll_directory.assert_called_once_with(str(sdk.parent))


def test_get_sdk_empty_path(ini, monkeypatch, tmp_path):
    sdk = tmp_path / "libPixieSDK.so"
    ini.read_dict({"Libraries": {"sdk": f'"{sdk}"'}})
    monkeypatch.setenv("PATH", "")
    monkeypatch.delattr(os, "add_dll_directory", raising=False)

    assert config.get_sdk() == str(sdk)
    assert os.environ["PATH"] == str(tmp_path)


def test_load_config(ini, tmp_path):
    section = {key: str(tmp_path / key) for key in config.FIRMWARE_KEYS}
    ini.read_dict({"Firmware.test": section})

    paths = config.load_config("test")

    assert paths == [tmp_path / key for key in config.FIRMWARE_KEYS]


def test_load_config_missing_section(ini):
    with pytest.raises(config.ConfigError, match=r"\[Firmware.nothere\]"):
        config.load_config("nothere")


def test_load_config_missing_key(ini, tmp_path):
    section = {key: str(tmp_path / key) for key in config.FIRMWARE_KEYS}
    del section["DSPVarFile"]
    ini.read_dict({"Firmware.test": section})

    with pytest.raises(config.ConfigError, match="missing: DSPVarFile"):
        config.load_config("test")


def test_cfd_weight(ini):
    # XIA's firmware
    assert config.cfd_weight() == 1
    ini.read_dict({"Firmware.default": {"SettingFile": "x.set"}})
    assert config.cfd_weight() == 1
    ini.read_dict({"Firmware.custom": {"CFDWeight": "0.3125"}})
    assert config.cfd_weight("custom") == 0.3125
    assert config.cfd_weight() == 1


@pytest.mark.parametrize("value", ["0", "-1", "abc"])
def test_cfd_weight_invalid(ini, value):
    ini.read_dict({"Firmware.default": {"CFDWeight": value}})
    with pytest.raises(config.ConfigError):
        config.cfd_weight()
