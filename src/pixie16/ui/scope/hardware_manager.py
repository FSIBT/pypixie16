"""
Hardware manager for PIXIE-16 scope with real-time parameter updates.
"""

import time
import threading
import logging
from dataclasses import dataclass
from pathlib import Path
import json
import numpy as np

try:
    import pixie16 as px
except ImportError:
    px = None

from importlib.resources import files

logger = logging.getLogger(__name__)

# Clock configuration of the 500 MHz, 14 bit Pixie-16 (Rev F) the scope is
# built for; used when a settings file carries no module metadata.
DEFAULT_MODULE_CONFIG = {"adc_msps": 500, "adc_clk_div": 5, "fpga_clk_mhz": 100}


def _module_config(module_data: dict) -> dict:
    """Clock configuration from the metadata of a settings-file module."""
    config = dict(DEFAULT_MODULE_CONFIG)
    metadata = module_data.get("metadata")
    if isinstance(metadata, dict):
        entries = metadata.get("config")
        if isinstance(entries, list) and entries and isinstance(entries[0], dict):
            for key in config:
                if key in entries[0]:
                    config[key] = entries[0][key]
    return config


def settings_to_channel_parameters(module_data: dict) -> list[dict[str, any]]:
    """Convert one module of a settings file to the scope's parameters.

    The settings file holds the raw DSP values (FPGA cycles, DAC counts,
    filter amplitudes). The scope, like the XIA SDK's
    read_single_channel_parameter, works in user units (µs, V, ADC
    counts). The conversions are those of the XIA PixieSDK channel
    parameter getters (sdk/src/pixie/pixie16/channel.cpp); OffsetDAC is
    converted with pypixie16's calc_offset_voltage (as in
    pixie16.read.Settings).

    Returns a list with one parameter dictionary per channel.
    """
    import struct

    from pixie16.read.settings.field_classes import calc_offset_voltage

    ch_in = module_data["channel"]["input"]
    mod_in = module_data.get("module", {}).get("input", {})

    config = _module_config(module_data)
    fpga_mhz = config["fpga_clk_mhz"]
    ffr = 2 ** int(mod_in.get("FastFilterRange", 0))
    sfr = 2 ** int(mod_in.get("SlowFilterRange", 0))

    def values(name):
        v = ch_in.get(name)
        return v if isinstance(v, list) else None

    def preamp_tau(v):
        # stored as the bit pattern of an IEEE 754 float
        if isinstance(v, int):
            return struct.unpack("f", struct.pack("I", v))[0]
        return float(v)

    simple = {
        # name in file: (scope name, conversion)
        "FastLength": ("TRIGGER_RISETIME", lambda v: v * ffr / fpga_mhz),
        "FastGap": ("TRIGGER_FLATTOP", lambda v: v * ffr / fpga_mhz),
        "SlowLength": ("ENERGY_RISETIME", lambda v: v * sfr / fpga_mhz),
        "SlowGap": ("ENERGY_FLATTOP", lambda v: v * sfr / fpga_mhz),
        "TraceLength": (
            "TRACE_LENGTH",
            lambda v: v / (config["adc_msps"] * ffr),
        ),
        "OffsetDAC": ("VOFFSET", lambda v: calc_offset_voltage(int(v))),
        "PreampTau": ("TAU", preamp_tau),
        "BaselinePercent": ("BASELINE_PERCENT", int),
        "BLcut": ("BLCUT", int),
        "ChanTrigStretch": ("ChanTrigStretch", lambda v: v / fpga_mhz),
        "ExternDelayLen": ("ExternDelayLen", lambda v: v / fpga_mhz),
        "FastTrigBackLen": ("FastTrigBackLen", lambda v: v / fpga_mhz),
        "MultiplicityMaskL": ("MultiplicityMaskL", int),
        "MultiplicityMaskH": ("MultiplicityMaskH", int),
        "ChanCSRa": ("CHANNEL_CSRA", int),
    }

    n_channels = max((len(v) for v in ch_in.values() if isinstance(v, list)), default=0)
    channels = [{} for _ in range(n_channels)]

    for file_name, (name, convert) in simple.items():
        v = values(file_name)
        if v is None:
            continue
        for ch, raw in enumerate(v):
            channels[ch][name] = convert(raw)

    fast_thresh = values("FastThresh")
    fast_length = values("FastLength")
    if fast_thresh is not None and fast_length is not None:
        for ch, (thresh, length) in enumerate(zip(fast_thresh, fast_length)):
            if length:
                channels[ch]["TRIGGER_THRESHOLD"] = thresh / (
                    length * config["adc_clk_div"]
                )

    paf_length = values("PAFlength")
    trigger_delay = values("TriggerDelay")
    if paf_length is not None and trigger_delay is not None:
        for ch, (paf, delay) in enumerate(zip(paf_length, trigger_delay)):
            channels[ch]["TRACE_DELAY"] = (paf - delay / ffr) / fpga_mhz * ffr

    # The energy filter of the scope needs SlowFilterRange (a module
    # parameter) and PeakSample, which can be set independently of
    # SlowLength and SlowGap; PEAK_SEP says which filter it belongs to
    if "SlowFilterRange" in mod_in:
        for params in channels:
            params["SLOW_FILTER_RANGE"] = int(mod_in["SlowFilterRange"])
    peak_sample = values("PeakSample")
    peak_sep = values("PeakSep")
    if peak_sample is not None and peak_sep is not None:
        for ch, (sample, sep) in enumerate(zip(peak_sample, peak_sep)):
            channels[ch]["PEAK_SAMPLE"] = int(sample)
            channels[ch]["PEAK_SEP"] = int(sep)

    return channels


@dataclass
class HardwareState:
    is_initialized: bool = False
    is_running: bool = False
    current_mode: str | None = None
    enabled_channels: list[int] = None
    current_parameters: dict[str, dict[str, any]] = None

    def __post_init__(self):
        if self.enabled_channels is None:
            self.enabled_channels = list(range(16))
        if self.current_parameters is None:
            self.current_parameters = {}


class DynamicPixieHardwareManager:
    CHANNELS_PER_MODULE = 16

    def __init__(self, physical_slot: int = 2, dummy_mode: bool = False):
        self.physical_slot = physical_slot
        self.dummy_mode = dummy_mode
        self.state = HardwareState()
        self.parameter_lock = threading.Lock()
        self.mode_transition_lock = threading.Lock()

        self.mode_parameter_templates = {
            "histogram": {
                "CaptureHistogram": True,
                "CaptureTrace": False,
                "CaptureSums": False,
                "GoodChannel": True,
            },
            "list": {
                "CaptureHistogram": False,
                "CaptureTrace": False,
                "CaptureSums": False,
                "GoodChannel": True,
                "EnableChannelVal": False,
            },
            "traces": {
                "CaptureHistogram": False,
                "CaptureTrace": True,
                "CaptureSums": True,
                "GoodChannel": True,
                "EnableChannelVal": False,
            },
        }

        self.parameter_cache = {}

        # Logical module index of ``physical_slot``. We boot exactly one
        # slot, so the SDK numbers it as module 0.
        self.module = 0

    def initialize_system(self) -> bool:
        if self.dummy_mode:
            logger.info("DUMMY MODE: Simulating PIXIE-16 initialization")
            self.state.is_initialized = True
            self._initialize_dummy_parameters()
            return True

        if px is None:
            raise RuntimeError("pypixie16 not available")

        try:
            logger.info(f"Initializing PIXIE-16 system in slot {self.physical_slot}")

            try:
                px.control.exit_system()
                time.sleep(0.5)
            except:
                pass

            px.control.init_and_boot(modules=[self.physical_slot], verbose=True)

            settings = px.control.read_settings()
            if len(settings) > 0:
                logger.info(
                    f"PIXIE-16 system initialized successfully with {len(settings)} modules"
                )
                self.state.is_initialized = True
                self._read_initial_parameters()
                return True
            else:
                raise RuntimeError("No modules found after initialization")

        except Exception as e:
            logger.error(f"PIXIE-16 initialization failed: {e}")
            return False

    def _initialize_dummy_parameters(self):
        default_params = {
            "TRIGGER_THRESHOLD": 1000,
            "TRIGGER_RISETIME": 0.1,
            "TRIGGER_FLATTOP": 0.1,
            "ENERGY_RISETIME": 2.0,
            "ENERGY_FLATTOP": 0.5,
            "TAU": 50.0,
            "TRACE_LENGTH": 2.0,
            "TRACE_DELAY": 0.5,
            "GoodChannel": True,
            "CaptureTrace": False,
        }

        for module in range(1):
            self.state.current_parameters[module] = {}
            for channel in range(16):
                self.state.current_parameters[module][channel] = default_params.copy()

    def _read_initial_parameters(self):
        if self.dummy_mode:
            return

        try:
            settings = px.control.read_settings()
            if not settings:
                return

            module_settings = settings[0]
            self.state.current_parameters[0] = {}

            for channel in range(16):
                channel_params = {}

                param_names = [
                    "TRIGGER_THRESHOLD",
                    "TRIGGER_RISETIME",
                    "TRIGGER_FLATTOP",
                    "ENERGY_RISETIME",
                    "ENERGY_FLATTOP",
                    "TAU",
                    "TRACE_LENGTH",
                    "TRACE_DELAY",
                    "VOFFSET",
                    "BASELINE_PERCENT",
                ]

                for param in param_names:
                    try:
                        raw_value = px.SDK.read_single_channel_parameter(
                            param, 0, channel, convert_bit_pattern=False
                        )
                        # Convert numpy types to Python types for compatibility with control.py
                        if hasattr(raw_value, "dtype"):  # numpy array/scalar
                            if np.issubdtype(raw_value.dtype, np.floating):
                                value = float(raw_value.item())
                            elif np.issubdtype(raw_value.dtype, np.integer):
                                value = int(raw_value.item())
                            else:
                                value = raw_value.item()
                        else:
                            value = raw_value
                        logger.debug(
                            f"Parameter {param} Ch{channel}: {raw_value} ({type(raw_value)}) -> {value} ({type(value)})"
                        )
                        channel_params[param] = value
                    except Exception as e:
                        import traceback

                        logger.warning(f"Could not read {param} for Ch{channel}: {e}")
                        logger.debug(
                            f"Full traceback for {param} Ch{channel}:\n{traceback.format_exc()}"
                        )

                self.state.current_parameters[0][channel] = channel_params

            logger.info("Initial parameters read from hardware")

        except Exception as e:
            logger.error(f"Failed to read initial parameters: {e}")

    def update_parameter(
        self, param_name: str, value: any, module: int = 0, channel: int = 0
    ) -> bool:
        # Same basic checks as update_parameters; reject before touching the
        # cache or the hardware
        if not 0 <= channel < self.CHANNELS_PER_MODULE:
            logger.warning(f"Invalid channel {channel} for {param_name}, skipping")
            return False
        if not self._is_valid_parameter(param_name, value):
            logger.warning(f"Invalid parameter {param_name}={value}, skipping")
            return False

        with self.parameter_lock:
            try:
                if module not in self.state.current_parameters:
                    self.state.current_parameters[module] = {}
                if channel not in self.state.current_parameters[module]:
                    self.state.current_parameters[module][channel] = {}

                old_value = self.state.current_parameters[module][channel].get(
                    param_name
                )
                self.state.current_parameters[module][channel][param_name] = value

                if not self.dummy_mode and self.state.is_initialized:
                    success = self._apply_parameter_to_hardware(
                        param_name, value, module, channel
                    )
                    if not success:
                        if old_value is not None:
                            self.state.current_parameters[module][channel][
                                param_name
                            ] = old_value
                        return False

                logger.debug(f"Updated {param_name}={value} on M{module}:Ch{channel}")
                return True

            except Exception as e:
                logger.error(f"Failed to update parameter {param_name}: {e}")
                return False

    def update_parameters(
        self, params: dict[str, any], module: int = 0, channel: int = 0
    ) -> bool:
        if not 0 <= channel < self.CHANNELS_PER_MODULE:
            logger.warning(f"Invalid channel {channel}, skipping")
            return False
        with self.parameter_lock:
            validated_params = {}
            for name, value in params.items():
                if self._is_valid_parameter(name, value):
                    validated_params[name] = value
                else:
                    logger.warning(f"Invalid parameter {name}={value}, skipping")

            if not validated_params:
                return False

            old_values = {}
            if (
                module in self.state.current_parameters
                and channel in self.state.current_parameters[module]
            ):
                old_values = {
                    name: self.state.current_parameters[module][channel].get(name)
                    for name in validated_params.keys()
                }

            if module not in self.state.current_parameters:
                self.state.current_parameters[module] = {}
            if channel not in self.state.current_parameters[module]:
                self.state.current_parameters[module][channel] = {}

            for name, value in validated_params.items():
                self.state.current_parameters[module][channel][name] = value

            if not self.dummy_mode and self.state.is_initialized:
                success = self._apply_parameters_to_hardware(
                    validated_params, module, channel
                )
                if not success:
                    for name, old_value in old_values.items():
                        if old_value is not None:
                            self.state.current_parameters[module][channel][name] = (
                                old_value
                            )
                    return False

            logger.info(
                f"Updated {len(validated_params)} parameters on M{module}:Ch{channel}"
            )
            return True

    # Parameters that must be set at module level, not channel level
    MODULE_PARAMETERS = {
        "MODULE_CSRA",
        "MODULE_CSRB",
        "MODULE_FORMAT",
        "MAX_EVENTS",
        "SYNCH_WAIT",
        "IN_SYNCH",
        "SLOW_FILTER_RANGE",
        "FAST_FILTER_RANGE",
        "FastTrigBackplaneEna",
        "CrateID",
        "SlotID",
        "ModID",
        "TrigConfig0",
        "TrigConfig1",
        "TrigConfig2",
        "TrigConfig3",
        "HOST_RT_PRESET",
    }

    # Bit parameters that must be routed through change_setting_from_dict
    # (these are bit fields within CHANNEL_CSRA, not standalone parameters).
    # change_setting_from_dict reads CSRA, flips the right bit, and writes it back.
    BIT_PARAMETERS = {"Gain", "GoodChannel", "CaptureTrace", "Polarity"}

    # CHANNEL_CSRA bit holding the signal polarity (set = positive), see
    # control._change_bit_parameter
    POLARITY_CSRA_BIT = 5

    # UI-only parameters that have no direct SDK equivalent.
    # These are display/debug values and must NOT be sent to the hardware.
    UI_ONLY_PARAMETERS = {"ENERGY_L", "ENERGY_G"}

    def _apply_parameter_to_hardware(
        self, param_name: str, value: any, module: int, channel: int
    ) -> bool:
        try:
            if param_name in self.UI_ONLY_PARAMETERS:
                logger.debug(f"Skipping UI-only parameter {param_name}")
                return True
            elif param_name in self.MODULE_PARAMETERS:
                readback = px.control.set_module_parameter(param_name, value, module)
                logger.debug(
                    f"Module param {param_name}: wrote={value}, readback={readback}"
                )
            elif param_name in self.BIT_PARAMETERS:
                settings = {"channels": [(module, channel)], param_name: value}
                px.control.change_setting_from_dict(settings, call_pixie=True)
            else:
                readback = px.control.set_channel_parameter(
                    param_name, value, module, channel
                )
                if readback is not None:
                    # Check if hardware accepted the value
                    try:
                        diff = abs(float(readback) - float(value))
                        tolerance = max(1.0, abs(float(value)) * 0.01)  # 1% or 1 unit
                        if diff > tolerance:
                            logger.warning(
                                f"{param_name}: wrote {value} but hardware returned {readback} "
                                f"on M{module}:Ch{channel}"
                            )
                            print(
                                f"  WARNING: {param_name} wrote={value} but hardware has {readback}"
                            )
                    except (ValueError, TypeError):
                        pass
            return True
        except Exception as e:
            logger.error(
                f"Hardware update failed for {param_name} on M{module}:Ch{channel}: {e}"
            )
            return False

    def _apply_parameters_to_hardware(
        self, params: dict[str, any], module: int, channel: int
    ) -> bool:
        all_ok = True
        for name, value in params.items():
            if not self._apply_parameter_to_hardware(name, value, module, channel):
                all_ok = False
        return all_ok

    def _is_valid_parameter(self, name: str, value: any) -> bool:
        if name == "TRIGGER_THRESHOLD":
            return isinstance(value, int | float) and 1 <= value <= 65535
        elif name in [
            "TRIGGER_RISETIME",
            "TRIGGER_FLATTOP",
            "ENERGY_RISETIME",
            "ENERGY_FLATTOP",
        ]:
            return isinstance(value, int | float) and value >= 0
        elif name in ["GoodChannel", "CaptureTrace"]:
            return isinstance(value, bool)
        return True

    SUPPORTED_MODES = ("histogram", "list", "traces")

    def start_mode(self, mode: str) -> bool:
        if mode not in self.SUPPORTED_MODES:
            # Reject before touching the hardware: an unknown mode must not
            # stop the current run or change any channel settings.
            logger.error(f"Unknown mode: {mode}")
            return False

        with self.mode_transition_lock:
            try:
                if self.state.is_running:
                    logger.info(f"Stopping current mode: {self.state.current_mode}")
                    self._stop_current_mode()
                    time.sleep(0.2)

                mode_settings = self._get_mode_settings(mode)
                if not self._apply_mode_settings(mode_settings):
                    logger.error(f"Failed to apply settings for {mode} mode")
                    return False

                if mode == "histogram":
                    success = self._start_histogram_mode()
                elif mode == "list":
                    success = self._start_list_mode()
                else:  # "traces"
                    success = self._start_traces_mode()

                if success:
                    self.state.is_running = True
                    self.state.current_mode = mode
                    logger.info(f"Successfully started {mode} mode")
                    return True
                else:
                    logger.error(f"Failed to start {mode} mode")
                    return False

            except Exception as e:
                logger.error(f"Mode transition to {mode} failed: {e}")
                return False

    # Per-channel parameters that are re-sent to the hardware on every start
    MODE_CHANNEL_PARAMETERS = (
        "TRIGGER_THRESHOLD",
        "TRIGGER_RISETIME",
        "TRIGGER_FLATTOP",
        "ENERGY_RISETIME",
        "ENERGY_FLATTOP",
        "TRACE_LENGTH",
        "TRACE_DELAY",
    )

    def _get_mode_settings(self, mode: str) -> dict[str, any]:
        channels = list(self.state.enabled_channels)
        base_settings = {
            "channels": [(self.module, ch) for ch in channels],
        }

        if mode in self.mode_parameter_templates:
            base_settings.update(self.mode_parameter_templates[mode])

        # Include current channel parameters for mode settings
        current_params = self._get_current_channel_parameters(channels)
        base_settings.update(current_params)

        return base_settings

    def _get_current_channel_parameters(self, channels: list[int]) -> dict[str, list]:
        """Return the cached value of each mode parameter, one entry per channel.

        The values are lists in the same order as ``channels`` so that
        ``change_setting_from_dict`` writes each channel's own value instead
        of copying one channel's tuning to all of them. A parameter that is
        not cached for every channel is left out, so the hardware keeps
        whatever it has for it.
        """
        module_params = self.state.current_parameters.get(self.module, {})
        params = {}
        for param_name in self.MODE_CHANNEL_PARAMETERS:
            values = [module_params.get(ch, {}).get(param_name) for ch in channels]
            if values and all(v is not None for v in values):
                params[param_name] = values
            else:
                logger.debug(
                    f"{param_name} not cached for all channels; not re-sending it"
                )
        return params

    def _apply_mode_settings(self, settings: dict[str, any]) -> bool:
        if self.dummy_mode:
            logger.info(f"DUMMY MODE: Applying settings: {settings}")
            return True

        try:
            # Debug: log the settings and their types
            logger.debug(f"Applying mode settings: {settings}")
            for key, value in settings.items():
                if key != "channels":
                    logger.debug(f"  {key}: {value} (type: {type(value)})")

            px.control.change_setting_from_dict(settings, call_pixie=True)
            logger.debug("Mode settings applied successfully")
            return True
        except Exception as e:
            logger.error(f"Failed to apply mode settings: {e}")
            import traceback

            logger.error(f"Full traceback: {traceback.format_exc()}")
            return False

    def _start_histogram_mode(self) -> bool:
        if self.dummy_mode:
            logger.info("DUMMY MODE: Starting histogram collection")
            return True

        try:
            px.control.start_histogram_run()
            logger.info("Histogram mode started")
            return True
        except Exception as e:
            logger.error(f"Failed to start histogram mode: {e}")
            return False

    def _start_list_mode(self) -> bool:
        if self.dummy_mode:
            logger.info("DUMMY MODE: Starting list mode")
            return True

        try:
            px.control.start_list_mode_run()

            time.sleep(0.3)
            try:
                run_active = px.control.check_run_status()
                logger.debug(f"List mode run status: {run_active}")
            except:
                logger.warning("Could not verify list mode run status")

            logger.info("List mode started")
            return True
        except Exception as e:
            logger.error(f"Failed to start list mode: {e}")
            return False

    def _start_traces_mode(self) -> bool:
        if self.dummy_mode:
            logger.info("DUMMY MODE: Starting traces mode")
            return True

        try:
            # Ensure system is initialized first
            if not self.state.is_initialized:
                logger.warning("PIXIE system not initialized, initializing now...")
                if not self.initialize_system():
                    logger.error("Failed to initialize PIXIE hardware")
                    return False

            # Note: trace parameters should already be set from settings file or UI.
            # Only set defaults if no parameters are cached for any channel.
            if not self.state.current_parameters.get(0, {}):
                try:
                    logger.info(
                        "No cached parameters - setting trace defaults for channel 0"
                    )
                    px.control.set_channel_parameter("TRACE_LENGTH", 1000, 0, 0)
                    px.control.set_channel_parameter("TRIGGER_THRESHOLD", 100, 0, 0)
                except Exception as e:
                    logger.warning(f"Could not configure trace parameters: {e}")

            # Start list mode for traces
            px.control.start_list_mode_run()

            # Verify it started
            time.sleep(0.5)  # Give it time to start
            try:
                run_active = px.control.check_run_status()
                if not run_active:
                    logger.error("List mode failed to start properly")
                    return False
            except Exception as e:
                logger.warning(f"Could not verify list mode run status: {e}")

            logger.info("Traces mode started successfully")
            return True
        except Exception as e:
            logger.error(f"Failed to start traces mode: {e}")
            return False

    def _stop_current_mode(self):
        if not self.state.is_running:
            return

        try:
            if not self.dummy_mode:
                px.control.end_run()
                time.sleep(0.1)

            self.state.is_running = False
            previous_mode = self.state.current_mode
            self.state.current_mode = None
            logger.info(f"Stopped {previous_mode} mode")

        except Exception as e:
            logger.error(f"Error stopping current mode: {e}")

    def read_histograms(self) -> dict[int, np.ndarray]:
        if self.state.current_mode != "histogram":
            return {}

        histograms = {}
        try:
            if self.dummy_mode:
                for channel in self.state.enabled_channels:
                    hist = np.zeros(32768, dtype=np.int32)
                    if np.random.random() > 0.7:
                        peak_pos = np.random.randint(1000, 20000)
                        peak_width = np.random.randint(50, 200)
                        counts = np.random.randint(10, 1000)

                        x = np.arange(
                            max(0, peak_pos - peak_width),
                            min(32768, peak_pos + peak_width),
                        )
                        gaussian = counts * np.exp(
                            -0.5 * ((x - peak_pos) / (peak_width / 4)) ** 2
                        )
                        hist[x] = gaussian.astype(np.int32)

                    histograms[channel] = hist
            else:
                module_channels = [
                    (self.module, ch) for ch in self.state.enabled_channels
                ]
                hist_list = px.control.read_histograms(module_channels)

                for i, channel in enumerate(self.state.enabled_channels):
                    if i < len(hist_list) and hist_list[i] is not None:
                        histograms[channel] = np.array(hist_list[i], dtype=np.int32)
                    else:
                        histograms[channel] = np.zeros(32768, dtype=np.int32)

        except Exception as e:
            logger.error(f"Error reading histograms: {e}")
            for channel in self.state.enabled_channels:
                histograms[channel] = np.zeros(32768, dtype=np.int32)

        return histograms

    def read_list_mode_data(self) -> list[any]:
        if self.dummy_mode or self.state.current_mode not in ["list", "traces"]:
            return []

        try:
            data_list = px.control.read_list_mode_fifo(check=False, threshold=1)
            if data_list:
                for i, data in enumerate(data_list):
                    pass  # Module data received
            return data_list if data_list else []

        except Exception as e:
            logger.error(f"Error reading list mode data: {e}")
            return []

    def get_hardware_timing_parameters(self, channel: int = 0) -> dict:
        try:
            params = {
                # Read from existing parameter cache
                "TRIGGER_RISETIME": self.get_parameter("TRIGGER_RISETIME", 0, channel),
                "TRIGGER_FLATTOP": self.get_parameter("TRIGGER_FLATTOP", 0, channel),
                "TRIGGER_THRESHOLD": self.get_parameter(
                    "TRIGGER_THRESHOLD", 0, channel
                ),
                "ENERGY_RISETIME": self.get_parameter("ENERGY_RISETIME", 0, channel),
                "ENERGY_FLATTOP": self.get_parameter("ENERGY_FLATTOP", 0, channel),
                "TAU": self.get_parameter("TAU", 0, channel),
            }

            # Filter out None values
            hardware_params = {}
            for key, value in params.items():
                if value is not None:
                    hardware_params[key] = value

            return hardware_params

        except Exception as e:
            logger.error(f"Failed to read hardware timing parameters: {e}")
            return {}

    def get_parameter(self, param_name: str, module: int = 0, channel: int = 0) -> any:
        try:
            if module in self.state.current_parameters:
                if channel in self.state.current_parameters[module]:
                    return self.state.current_parameters[module][channel].get(
                        param_name
                    )
        except Exception as e:
            logger.error(f"Error getting parameter {param_name}: {e}")
        return None

    def get_all_parameters(self, module: int = 0, channel: int = 0) -> dict[str, any]:
        try:
            if module in self.state.current_parameters:
                if channel in self.state.current_parameters[module]:
                    return self.state.current_parameters[module][channel].copy()
        except Exception as e:
            logger.error(f"Error getting parameters for M{module}:Ch{channel}: {e}")
        return {}

    def read_parameter_from_hardware(
        self, param_name: str, module: int = 0, channel: int = 0
    ) -> any:
        if self.dummy_mode or not self.state.is_initialized:
            return self.get_parameter(param_name, module, channel)

        try:
            raw_value = px.SDK.read_single_channel_parameter(
                param_name, module, channel, convert_bit_pattern=False
            )
            # Convert numpy types to Python types for compatibility
            if hasattr(raw_value, "dtype"):  # numpy array/scalar
                if np.issubdtype(raw_value.dtype, np.floating):
                    return float(raw_value.item())
                elif np.issubdtype(raw_value.dtype, np.integer):
                    return int(raw_value.item())
                else:
                    return raw_value.item()
            else:
                return raw_value
        except Exception as e:
            logger.error(f"Failed to read {param_name} from hardware: {e}")
            return self.get_parameter(param_name, module, channel)

    def refresh_parameter_cache(self, module: int = 0, channel: int = 0):
        if self.dummy_mode or not self.state.is_initialized:
            return

        param_names = [
            "TRIGGER_THRESHOLD",
            "TRIGGER_RISETIME",
            "TRIGGER_FLATTOP",
            "ENERGY_RISETIME",
            "ENERGY_FLATTOP",
            "TAU",
            "TRACE_LENGTH",
            "TRACE_DELAY",
            "VOFFSET",
            "BASELINE_PERCENT",
            "BASELINE_AVERAGE",
            "BLCUT",
            "XDT",
            "EMIN",
            "CFDDelay",
            "CFDScale",
            "CFDThresh",
            "ChanTrigStretch",
            "ExternDelayLen",
            "MultiplicityMaskL",
            "MultiplicityMaskH",
        ]

        updated_params = {}
        for param in param_names:
            try:
                value = self.read_parameter_from_hardware(param, module, channel)
                if value is not None:
                    updated_params[param] = value
            except Exception as e:
                logger.warning(f"Could not refresh {param}: {e}")
        # needed to convert ENERGY_RISETIME/FLATTOP to SlowLength/SlowGap
        try:
            updated_params["SLOW_FILTER_RANGE"] = int(
                px.SDK.read_single_module_parameter("SLOW_FILTER_RANGE", module)
            )
        except Exception as e:
            logger.warning(f"Could not refresh SLOW_FILTER_RANGE: {e}")

        if updated_params:
            with self.parameter_lock:
                if module not in self.state.current_parameters:
                    self.state.current_parameters[module] = {}
                if channel not in self.state.current_parameters[module]:
                    self.state.current_parameters[module][channel] = {}

                self.state.current_parameters[module][channel].update(updated_params)
                logger.debug(
                    f"Refreshed {len(updated_params)} parameters from hardware"
                )

    def stop_acquisition(self):
        with self.mode_transition_lock:
            self._stop_current_mode()

    def read_from_dictionary(self, settings_dict: dict) -> bool:
        try:
            if not settings_dict or len(settings_dict) == 0:
                logger.warning("Empty settings dictionary provided")
                return False

            # Extract first module settings (typical case)
            module_data = (
                settings_dict[0] if isinstance(settings_dict, list) else settings_dict
            )

            if "channel" not in module_data or "input" not in module_data["channel"]:
                logger.error("Invalid settings dictionary structure")
                return False

            channel_inputs = module_data["channel"]["input"]
            channel_params = settings_to_channel_parameters(module_data)

            # Initialize parameters for module 0
            if 0 not in self.state.current_parameters:
                self.state.current_parameters[0] = {}

            for channel in range(16):
                if channel not in self.state.current_parameters[0]:
                    self.state.current_parameters[0][channel] = {}

            # Handle polarity from the ChanCSRa bit field. This must match the
            # write path (control._change_bit_parameter): bit 5 set means a
            # positive signal, cleared means negative.
            if "ChanCSRa" in channel_inputs:
                csra_values = channel_inputs["ChanCSRa"]
                for channel in range(16):
                    if isinstance(csra_values, list) and len(csra_values) > channel:
                        csra = int(csra_values[channel])
                        polarity_bit = (csra >> self.POLARITY_CSRA_BIT) & 1
                        polarity_text = "positive" if polarity_bit else "negative"
                        self.state.current_parameters[0][channel]["Polarity"] = (
                            polarity_text
                        )

            for channel, params in enumerate(channel_params[:16]):
                self.state.current_parameters[0][channel].update(params)

            logger.info("Parameters loaded from dictionary successfully")
            return True

        except Exception as e:
            logger.error(f"Failed to load from dictionary: {e}")
            return False

    def load_default_settings(self) -> bool:
        try:
            data_path = files("pixie16") / "data"
            with data_path.joinpath("default.json").open("r") as f:
                default_data = json.load(f)

            return self.read_from_dictionary(default_data)

        except Exception as e:
            logger.error(f"Failed to load default settings: {e}")
            return False

    def apply_settings_file(self, filename) -> bool:
        """Write a pixie16 settings JSON file to the module and update the cache.

        Returns True if the settings were written to the hardware, False if
        only the cache was updated (dummy mode / no hardware). Raises on
        an invalid file or a failed hardware write. The run must be stopped.
        """
        filename = Path(filename)
        with filename.open() as f:
            settings_dict = json.load(f)

        if not self.read_from_dictionary(settings_dict):
            raise ValueError(f"{filename.name} is not a valid pixie16 settings file")

        if self.dummy_mode or not self.state.is_initialized:
            return False

        px.control.write_settings_from_file(filename)
        # Cache what the hardware actually accepted
        for channel in range(16):
            self.refresh_parameter_cache(self.module, channel)
        return True

    def default_channel_parameters(self, channel: int) -> dict[str, any]:
        """Parameters for ``channel`` from the packaged default settings.

        Neither the cache nor the hardware is changed.
        """
        scratch = DynamicPixieHardwareManager(self.physical_slot, dummy_mode=True)
        if not scratch.load_default_settings():
            return {}
        return scratch.get_all_parameters(0, channel)

    def cleanup(self):
        try:
            self.stop_acquisition()

            if not self.dummy_mode and self.state.is_initialized:
                pass

            logger.info("Hardware manager cleaned up")
        except Exception as e:
            logger.error(f"Error during cleanup: {e}")

    def get_state(self) -> HardwareState:
        return self.state
