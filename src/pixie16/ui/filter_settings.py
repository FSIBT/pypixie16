"""Settings of the Pixie-16 filters, shared by the scope and the binary browser.

This module does not need Qt: it holds the limits of XIA's PixieSDK for
the filter parameters, the clocks of the module types and the conversion
of a settings file to the parameters (in user units) of the scope.
"""

# Limits of XIA's PixieSDK (hw::limit in sdk/include/pixie/pixie16/defs.hpp)
FAST_THRESHOLD_MAX = 65535  # FastThresh is 16 bits
FASTFILTER_MAX_LEN = 127  # FastLength + FastGap
FASTLENGTH_MIN_LEN = 2
SLOWFILTER_MAX_LEN = 127  # SlowLength + SlowGap
SLOWLENGTH_MIN_LEN = 2
SLOWGAP_MIN_LEN = 3
CFDDELAY_MIN = 1  # FPGA cycles
CFDDELAY_MAX = 63
CFDSCALE_MAX = 7
CFDTHRESH_MIN = 1
CFDTHRESH_MAX = 65535

# FPGA clock (MHz) and ADC samples per FPGA cycle (adc_clk_div) per module
# type (PixieSDK sdk/src/pixie/eeprom.cpp: fpga_clk_mhz = adc_msps / adc_clk_div)
MODULE_CLOCKS = {"100MHz": (100, 1), "250MHz": (125, 2), "500MHz": (100, 5)}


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
