"""Unit tests for the scope's DynamicPixieHardwareManager (no Qt, no hardware)."""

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
