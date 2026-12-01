"""Hardware integration tests for the scope's DynamicPixieHardwareManager.

All tests here talk to a real Pixie-16 crate and are marked ``hardware``,
so they are skipped unless pytest is run with ``--hardware``:

    pytest tests/test_pixie_scope_integration.py --hardware

The module is booted in the slot given by the PIXIE16_TEST_SLOT
environment variable (default 2). The module's settings are saved before
each test and restored afterwards.
"""

import logging
import os
import time

import pytest

import pixie16 as px
from pixie16.ui.scope.hardware_manager import DynamicPixieHardwareManager
from pixie16.ui.scope.parameter_validation import PixieParameterValidator

logger = logging.getLogger(__name__)

pytestmark = pytest.mark.hardware

HARDWARE_SLOT = int(os.environ.get("PIXIE16_TEST_SLOT", "2"))

# Parameters that are integers on the module and read back exactly
INTEGER_PARAMETERS = {"TRIGGER_THRESHOLD", "EMIN"}


# ============================================================================
# FIXTURES
# ============================================================================


@pytest.fixture(scope="module")
def booted_manager():
    hw_manager = DynamicPixieHardwareManager(
        physical_slot=HARDWARE_SLOT, dummy_mode=False
    )
    try:
        initialized = hw_manager.initialize_system()
    except Exception as e:
        pytest.skip(f"Hardware not available: {e}")
    if not initialized:
        pytest.skip(f"Hardware not available (could not boot slot {HARDWARE_SLOT})")

    yield hw_manager

    hw_manager.cleanup()


@pytest.fixture
def real_hardware_manager(booted_manager):
    """The booted manager; the module settings are restored after the test."""
    with px.control.temporary_settings():
        yield booted_manager
        if booted_manager.state.is_running:
            booted_manager.stop_acquisition()
    # The cache still holds the test's values; start_mode re-sends cached
    # values, so bring it back in line with the restored hardware settings.
    for channel in range(16):
        booted_manager.refresh_parameter_cache(booted_manager.module, channel)


@pytest.fixture
def validator_500mhz():
    return PixieParameterValidator(module_type="500MHz")


@pytest.fixture
def sample_parameters():
    return {
        "TRIGGER_THRESHOLD": 1000,
        "TRIGGER_RISETIME": 0.1,
        "TRIGGER_FLATTOP": 0.1,
        "ENERGY_RISETIME": 2.0,
        "ENERGY_FLATTOP": 0.5,
        "TRACE_LENGTH": 2.0,
        "TRACE_DELAY": 0.5,
        "VOFFSET": 0.0,
        "TAU": 50.0,
        "EMIN": 0,
    }


def read_back(manager, name, channel=0):
    return manager.read_parameter_from_hardware(
        name, module=manager.module, channel=channel
    )


def assert_read_back(manager, name, expected, channel=0):
    value = read_back(manager, name, channel)
    if name in INTEGER_PARAMETERS:
        assert value == expected, name
    else:
        # time parameters are quantized to FPGA clock ticks
        assert value == pytest.approx(expected, abs=0.02), name
    return value


# ============================================================================
# CONNECTION
# ============================================================================


class TestHardwareConnection:
    def test_hardware_initialization(self, real_hardware_manager):
        assert real_hardware_manager.state.is_initialized is True
        assert real_hardware_manager.dummy_mode is False

    def test_settings_can_be_read(self, real_hardware_manager):
        settings = px.control.read_settings()
        assert len(settings) >= 1

    def test_initial_parameters_cached_for_all_channels(self, real_hardware_manager):
        cache = real_hardware_manager.state.current_parameters[
            real_hardware_manager.module
        ]
        for channel in range(16):
            assert "TRIGGER_THRESHOLD" in cache[channel]


# ============================================================================
# PARAMETER WRITE / READ BACK
# ============================================================================


class TestParameterHardwareSync:
    def test_parameter_write_read_verification(self, real_hardware_manager):
        assert real_hardware_manager.update_parameter("TRIGGER_THRESHOLD", 1500, 0, 0)
        assert_read_back(real_hardware_manager, "TRIGGER_THRESHOLD", 1500)

    @pytest.mark.parametrize("voltage", [-1.0, -0.5, 0.0, 0.5, 1.0])
    def test_voltage_offset_hardware_sync(self, real_hardware_manager, voltage):
        assert real_hardware_manager.update_parameter("VOFFSET", voltage, 0, 0)
        value = read_back(real_hardware_manager, "VOFFSET")
        assert value == pytest.approx(voltage, abs=0.01)

    @pytest.mark.parametrize(
        "name, value",
        [
            ("TRIGGER_RISETIME", 0.1),
            ("TRIGGER_FLATTOP", 0.1),
            ("ENERGY_RISETIME", 2.0),
            ("ENERGY_FLATTOP", 0.5),
        ],
    )
    def test_timing_parameter_precision(self, real_hardware_manager, name, value):
        assert real_hardware_manager.update_parameter(name, value, 0, 0)
        assert_read_back(real_hardware_manager, name, value)

    def test_batch_parameter_sync(self, real_hardware_manager, sample_parameters):
        assert real_hardware_manager.update_parameters(sample_parameters, 0, 0)
        for name, expected in sample_parameters.items():
            assert_read_back(real_hardware_manager, name, expected)

    def test_multi_channel_parameter_sync(self, real_hardware_manager):
        thresholds = [1000 + 100 * ch for ch in range(16)]
        for channel, threshold in enumerate(thresholds):
            assert real_hardware_manager.update_parameter(
                "TRIGGER_THRESHOLD", threshold, 0, channel
            )
        for channel, threshold in enumerate(thresholds):
            assert_read_back(
                real_hardware_manager, "TRIGGER_THRESHOLD", threshold, channel
            )

    @pytest.mark.parametrize("voltage", [-1.5, -0.1, 0.1, 1.5])
    def test_voltage_precision(self, real_hardware_manager, voltage):
        assert real_hardware_manager.update_parameter("VOFFSET", voltage, 0, 0)
        assert read_back(real_hardware_manager, "VOFFSET") == pytest.approx(
            voltage, abs=0.005
        )

    @pytest.mark.parametrize("risetime", [0.04, 0.1, 0.15, 1.0])
    def test_timing_quantization(self, real_hardware_manager, risetime):
        assert real_hardware_manager.update_parameter(
            "TRIGGER_RISETIME", risetime, 0, 0
        )
        value = read_back(real_hardware_manager, "TRIGGER_RISETIME")
        # read back is a whole number of 10 ns FPGA ticks
        assert value / 0.01 == pytest.approx(round(value / 0.01), abs=0.05)

    def test_rapid_parameter_updates(self, real_hardware_manager):
        start = time.monotonic()
        for i in range(10):
            assert real_hardware_manager.update_parameter(
                "TRIGGER_THRESHOLD", 1000 + 100 * i, 0, i
            )
        assert time.monotonic() - start < 5.0


# ============================================================================
# ERROR HANDLING
# ============================================================================


class TestHardwareErrorHandling:
    def test_invalid_parameter_rejection(self, real_hardware_manager):
        assert not real_hardware_manager.update_parameter("INVALID_PARAM", 100, 0, 0)

    def test_out_of_range_parameter_handling(self, real_hardware_manager):
        before = read_back(real_hardware_manager, "TRIGGER_THRESHOLD")
        assert not real_hardware_manager.update_parameter(
            "TRIGGER_THRESHOLD", 100000, 0, 0
        )
        assert read_back(real_hardware_manager, "TRIGGER_THRESHOLD") == before

    def test_invalid_channel_handling(self, real_hardware_manager):
        assert not real_hardware_manager.update_parameter(
            "TRIGGER_THRESHOLD", 1000, 0, 16
        )

    def test_hardware_state_recovery(self, real_hardware_manager):
        was_running = real_hardware_manager.state.is_running
        assert real_hardware_manager.start_mode("invalid_mode") is False
        assert real_hardware_manager.state.is_running == was_running


# ============================================================================
# ACQUISITION MODES
# ============================================================================


class TestAcquisitionModes:
    @pytest.mark.parametrize("mode", ["histogram", "list", "traces"])
    def test_start_and_stop_mode(self, real_hardware_manager, mode):
        assert real_hardware_manager.start_mode(mode)
        assert real_hardware_manager.state.current_mode == mode
        assert real_hardware_manager.state.is_running
        time.sleep(0.5)

        real_hardware_manager.stop_acquisition()
        assert real_hardware_manager.state.is_running is False
        assert not px.control.check_run_status()

    def test_mode_start_keeps_per_channel_parameters(self, real_hardware_manager):
        """Starting a run must not copy channel 0's tuning to other channels."""
        thresholds = {0: 1100, 1: 1700}
        for channel, threshold in thresholds.items():
            assert real_hardware_manager.update_parameter(
                "TRIGGER_THRESHOLD", threshold, 0, channel
            )

        for mode in ["histogram", "list", "traces"]:
            assert real_hardware_manager.start_mode(mode)
            real_hardware_manager.stop_acquisition()
            for channel, threshold in thresholds.items():
                assert_read_back(
                    real_hardware_manager, "TRIGGER_THRESHOLD", threshold, channel
                )


# ============================================================================
# FULL WORKFLOW
# ============================================================================


class TestSystemIntegration:
    def test_complete_hardware_integration_workflow(
        self, real_hardware_manager, validator_500mhz
    ):
        test_params = {
            "TRIGGER_THRESHOLD": 1500,
            "TRIGGER_RISETIME": 0.12,
            "TRIGGER_FLATTOP": 0.08,
            "ENERGY_RISETIME": 2.5,
            "ENERGY_FLATTOP": 0.6,
            "TRACE_LENGTH": 4.0,
            "TRACE_DELAY": 1.0,
            "VOFFSET": -0.3,
            "TAU": 75.0,
        }
        validated = validator_500mhz.validate_parameter_set(test_params, 0, 0)
        assert set(validated) == set(test_params)

        channels = [0, 4, 8, 12, 15]
        for channel in channels:
            assert real_hardware_manager.update_parameters(validated, 0, channel)
            assert_read_back(real_hardware_manager, "TRIGGER_THRESHOLD", 1500, channel)
            assert read_back(
                real_hardware_manager, "VOFFSET", channel
            ) == pytest.approx(-0.3, abs=0.01)

        for mode in ["histogram", "list", "traces"]:
            assert real_hardware_manager.start_mode(mode)
            time.sleep(1.0)
            assert real_hardware_manager.state.is_running
            assert real_hardware_manager.state.current_mode == mode
            real_hardware_manager.stop_acquisition()
            assert real_hardware_manager.state.is_running is False

        for channel in channels:
            assert_read_back(real_hardware_manager, "TRIGGER_THRESHOLD", 1500, channel)
