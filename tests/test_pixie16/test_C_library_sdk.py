"""Tests for the ctypes wrapper around XIA's SDK (no hardware needed)."""

import subprocess
import sys
import textwrap

import pytest

from pixie16 import C_library_sdk as SDK

# Calls every public SDK wrapper with the C library replaced by the mock that
# load_library() installs when XIA's library is missing. This runs in a
# subprocess, so that a segfault fails the test instead of killing pytest.
MOCK_CALLS = textwrap.dedent(
    """
    import tempfile
    from pathlib import Path

    from pixie16 import C_library_sdk as SDK

    SDK.config.get_sdk = lambda: None  # make sure the real library is not used
    assert not SDK.load_library()

    tmp = Path(tempfile.mkdtemp())
    firmware = []
    for name in ["com.bin", "sp.bin", "dsp.ldr", "dsp.var", "settings.json"]:
        (tmp / name).write_text("")
        firmware.append(tmp / name)
    com, sp, dsp_code, dsp_var, setting = firmware

    calls = {
        "acquire_adc_trace": (0,),
        "adjust_offsets": (0,),
        "baseline_cut_finder": (0, 0),
        "boot_module": (setting, com, sp, dsp_code, dsp_var, 0),
        "check_external_FIFO_status": (0,),
        "check_run_status": (0,),
        "copy_DSP_parameters": (1, 0, 0, [[True] * 16]),
        "end_run": (0,),
        "exit_system": (0,),
        "init_system": ([2], False, False),
        "load_dsp_parameters_from_file": (setting,),
        "read_data_from_external_FIFO": (0, 4),
        "read_histogram_from_module": (0, 0),
        "read_module_info": (0,),
        "read_baselines": (0,),
        "read_single_channel_parameter": ("CHANNEL_CSRA", 0, 0),
        "read_single_module_parameter": ("MODULE_CSRB", 0, True),
        "read_statistics_from_module": (0,),
        "save_dsp_parameters_as_json": (tmp / "out.json",),
        "set_DACs": (0,),
        "start_histogram_run": (0,),
        "start_list_mode_run": (0,),
        "tau_finder": (0,),
        "write_single_channel_parameter": ("TRIGGER_THRESHOLD", 100, 0, 0),
        "write_single_module_parameter": ("MODULE_CSRB", [False] * 32, 0),
        "converter_IEEE754_to_ulong": (1.5,),
        "converter_ulong_to_IEEE754": (0,),
    }
    assert set(calls) == set(SDK.__all__), set(SDK.__all__) ^ set(calls)
    for name, args in calls.items():
        getattr(SDK, name)(*args)
        print("OK", name, flush=True)
    """
)


def test_every_sdk_function_is_safe_in_mock_mode():
    result = subprocess.run(
        [sys.executable, "-c", MOCK_CALLS],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "error" not in result.stdout.lower(), result.stdout
    for name in SDK.__all__:
        assert f"OK {name}\n" in result.stdout


def test_mock_library_returns_success():
    SDK.load_library()
    if not SDK.is_mocked():
        pytest.skip("XIA SDK library is installed")
    assert SDK.SDK.Pixie16EndRun(0) == 0
    assert SDK.check_run_status(0) is False
    assert SDK.check_external_FIFO_status(0) == 0


def test_all_lists_every_documented_sdk_wrapper():
    for name in SDK.__all__:
        assert callable(getattr(SDK, name)), name

    # the module docstring has a table "SDK name -> python name"
    documented = {
        line.removeprefix("     - ").strip()
        for line in SDK.__doc__.splitlines()
        if line.startswith("     - ")
    } - {"python name"}
    assert "copy_DSP_parameters" in documented
    assert documented <= set(SDK.__all__)
