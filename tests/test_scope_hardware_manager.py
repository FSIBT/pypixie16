"""Unit tests for the scope's DynamicPixieHardwareManager (no Qt, no hardware)."""

import json
from pathlib import Path
from unittest import mock

import pytest

from pixie16.ui.scope.hardware_manager import DynamicPixieHardwareManager


@pytest.fixture
def manager():
    hw = DynamicPixieHardwareManager(physical_slot=2, dummy_mode=True)
    assert hw.initialize_system()
    return hw


def test_start_mode_rejects_unknown_mode_before_touching_hardware(manager):
    applied = []
    manager._apply_mode_settings = lambda settings: applied.append(settings) or True

    assert manager.start_mode("no-such-mode") is False
    assert applied == []
    assert manager.state.is_running is False


def test_start_mode_known_mode_applies_settings(manager):
    applied = []
    manager._apply_mode_settings = lambda settings: applied.append(settings) or True

    assert manager.start_mode("traces") is True
    assert len(applied) == 1
    assert manager.state.current_mode == "traces"


@pytest.mark.parametrize(
    "name, value, channel",
    [
        ("TRIGGER_THRESHOLD", 100000, 0),
        ("TRIGGER_THRESHOLD", 0, 0),
        ("TRIGGER_RISETIME", -0.5, 0),
        ("GoodChannel", "yes", 0),
        ("TRIGGER_THRESHOLD", 1000, 16),
        ("TRIGGER_THRESHOLD", 1000, -1),
    ],
)
def test_update_parameter_rejects_invalid_values(manager, name, value, channel):
    before = manager.get_all_parameters(0, 0)
    assert manager.update_parameter(name, value, 0, channel) is False
    assert manager.get_all_parameters(0, 0) == before
    assert 16 not in manager.state.current_parameters[0]


def test_update_parameter_accepts_valid_value(manager):
    assert manager.update_parameter("TRIGGER_THRESHOLD", 1500, 0, 3) is True
    assert manager.get_parameter("TRIGGER_THRESHOLD", 0, 3) == 1500


def test_mode_settings_are_per_channel(manager):
    """Each channel keeps its own tuning when a run is started.

    change_setting_from_dict writes list values element-wise to the
    channels listed in "channels"; a scalar would go to every channel.
    """
    manager.state.enabled_channels = [0, 3, 7]
    params = manager.state.current_parameters[manager.module]
    params[0]["TRIGGER_THRESHOLD"] = 100
    params[3]["TRIGGER_THRESHOLD"] = 300
    params[7]["TRIGGER_THRESHOLD"] = 700
    params[7]["ENERGY_RISETIME"] = 4.0

    settings = manager._get_mode_settings("traces")

    assert settings["channels"] == [(manager.module, ch) for ch in (0, 3, 7)]
    assert settings["TRIGGER_THRESHOLD"] == [100, 300, 700]
    assert settings["ENERGY_RISETIME"] == [2.0, 2.0, 4.0]


def test_mode_settings_skip_parameters_not_cached_for_every_channel(manager):
    manager.state.enabled_channels = [0, 1]
    del manager.state.current_parameters[manager.module][1]["TRACE_DELAY"]

    settings = manager._get_mode_settings("traces")

    assert "TRACE_DELAY" not in settings
    assert settings["TRACE_LENGTH"] == [2.0, 2.0]


def _unmocked_change_bit_parameter():
    """control._change_bit_parameter as written, even when pixie16 mocks control.

    Without the XIA SDK, pixie16/__init__.py replaces every function in
    pixie16.control with a Mock, so load a private copy of the module.
    """
    import importlib.util

    import pixie16

    path = pixie16.control.__file__
    spec = importlib.util.spec_from_file_location("pixie16._control_unmocked", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module._change_bit_parameter


@pytest.mark.parametrize("polarity", ["positive", "negative"])
@pytest.mark.parametrize("other_bits", [0, 0xFFFFFFFF & ~(1 << 5), 1, 4])
def test_polarity_round_trip_through_chan_csra(manager, polarity, other_bits):
    """Reading ChanCSRa must decode the polarity bit that the write path sets."""
    change_bit = _unmocked_change_bit_parameter()
    bits = [bool(other_bits & (1 << (31 - i))) for i in range(32)]
    bits = change_bit("Polarity", polarity, bits)
    csra = sum(1 << (31 - i) for i, bit in enumerate(bits) if bit)

    settings = {"channel": {"input": {"ChanCSRa": [csra] * 16}}}
    assert manager.read_from_dictionary(settings)

    for ch in range(16):
        assert manager.get_parameter("Polarity", 0, ch) == polarity
        assert manager.get_parameter("CHANNEL_CSRA", 0, ch) == csra


DEFAULT_SETTINGS = (
    Path(__file__).parents[1] / "src" / "pixie16" / "data" / "default.json"
)


def test_apply_settings_file_writes_to_hardware(manager, monkeypatch):
    import pixie16 as px

    write = mock.Mock()
    monkeypatch.setattr(px.control, "write_settings_from_file", write)
    refreshed = []
    monkeypatch.setattr(
        manager, "refresh_parameter_cache", lambda m, ch: refreshed.append((m, ch))
    )
    manager.dummy_mode = False

    assert manager.apply_settings_file(DEFAULT_SETTINGS) is True

    write.assert_called_once_with(DEFAULT_SETTINGS)
    assert refreshed == [(manager.module, ch) for ch in range(16)]
    # FastThresh of channel 3 in default.json
    data = json.loads(DEFAULT_SETTINGS.read_text())
    expected = data[0]["channel"]["input"]["FastThresh"][3]
    assert manager.get_parameter("TRIGGER_THRESHOLD", 0, 3) == expected


def test_apply_settings_file_in_dummy_mode_only_updates_cache(manager):
    assert manager.apply_settings_file(DEFAULT_SETTINGS) is False
    assert manager.get_parameter("Polarity", 0, 0) in ("positive", "negative")


def test_apply_settings_file_rejects_a_preset(manager, tmp_path):
    preset = tmp_path / "preset.json"
    preset.write_text(json.dumps({"TRIGGER_THRESHOLD": 10, "channel": 3}))
    with pytest.raises(ValueError):
        manager.apply_settings_file(preset)


def test_default_channel_parameters_leave_cache_alone(manager):
    before = manager.get_all_parameters(0, 3)
    defaults = manager.default_channel_parameters(3)
    assert "TRIGGER_THRESHOLD" in defaults
    assert manager.get_all_parameters(0, 3) == before


def test_mode_settings_use_manager_module(manager):
    manager.module = 1
    manager.state.current_parameters[1] = {0: {"TRIGGER_THRESHOLD": 42}}
    manager.state.enabled_channels = [0]

    settings = manager._get_mode_settings("list")

    assert settings["channels"] == [(1, 0)]
    assert settings["TRIGGER_THRESHOLD"] == [42]
