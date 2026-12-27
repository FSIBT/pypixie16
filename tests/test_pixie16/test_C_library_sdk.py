"""Tests for the ctypes wrapper around XIA's SDK (no hardware needed)."""

import ctypes
import subprocess
import sys
import textwrap
from unittest import mock

import numpy as np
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

    SDK.config.get_sdk = lambda **kwargs: None  # make sure the real library is not used
    assert not SDK.load_library()

    tmp = Path(tempfile.mkdtemp())
    firmware = []
    for name in ["com.bin", "sp.bin", "dsp.ldr", "dsp.var", "settings.json"]:
        (tmp / name).write_text("")
        firmware.append(tmp / name)
    com, sp, dsp_code, dsp_var, setting = firmware

    calls = {
        "acquire_adc_trace": (0,),
        "add_error_handler": (print,),
        "remove_error_handler": (print,),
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


def test_every_sdk_function_is_safe_in_mock_mode(tmp_path):
    import os

    # use an empty config directory, so that a local config.ini with an SDK
    # does not change the result
    env = dict(os.environ, XDG_CONFIG_HOME=str(tmp_path), HOME=str(tmp_path))
    result = subprocess.run(
        [sys.executable, "-c", MOCK_CALLS],
        capture_output=True,
        text=True,
        timeout=120,
        env=env,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "ERROR" not in result.stderr, result.stderr
    assert "error" not in result.stdout.replace("_error_", ""), result.stdout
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


@pytest.fixture
def failing_sdk(monkeypatch):
    """A fake C-library whose error text is NUL padded like XIA's."""
    fake = mock.MagicMock()

    def return_code_text(code, buffer, size):
        buffer.raw = b"Something went wrong" + b"\x00" * (size - 20)
        return 0

    fake.PixieGetReturnCodeText.side_effect = return_code_text
    fake.Pixie16EndRun.return_value = -3
    monkeypatch.setattr(SDK, "SDK", fake)
    return fake


@pytest.fixture
def handler_list(monkeypatch):
    monkeypatch.setattr(SDK, "_error_handlers", [])


def test_check_return_code_success(failing_sdk, handler_list, capsys):
    handler = mock.Mock()
    SDK.add_error_handler(handler)
    assert SDK.check_return_code(0, "f") is True
    assert SDK.check_return_code(1, "f") is True
    handler.assert_not_called()
    assert capsys.readouterr().err == ""


def test_check_return_code_reports_error(failing_sdk, handler_list, capsys):
    messages = []
    SDK.add_error_handler(messages.append)

    assert SDK.check_return_code(-3, "end_run") is False

    assert messages == ["end_run failed with error code -3: Something went wrong"]
    assert "\x00" not in messages[0]
    err = capsys.readouterr().err
    assert "ERROR" in err
    assert "end_run failed with error code -3: Something went wrong" in err


def test_sdk_wrapper_calls_handler(failing_sdk, handler_list):
    messages = []
    SDK.add_error_handler(messages.append)
    SDK.end_run(0)
    assert len(messages) == 1
    assert messages[0].startswith("end_run failed with error code -3")


def test_failing_handler_does_not_break_sdk_call(failing_sdk, handler_list):
    def broken(message):
        raise RuntimeError("handler bug")

    messages = []
    SDK.add_error_handler(broken)
    SDK.add_error_handler(messages.append)

    assert SDK.check_return_code(-3, "end_run") is False
    assert len(messages) == 1


def test_add_and_remove_error_handler(failing_sdk, handler_list):
    handler = mock.Mock()
    SDK.add_error_handler(handler)
    SDK.add_error_handler(handler)  # registering twice has no effect
    SDK.check_return_code(-3, "f")
    assert handler.call_count == 1

    SDK.remove_error_handler(handler)
    SDK.remove_error_handler(handler)  # removing twice is fine
    SDK.check_return_code(-3, "f")
    assert handler.call_count == 1


@pytest.fixture
def ok_sdk(monkeypatch):
    fake = mock.MagicMock()
    for name in [
        "Pixie16BootModule",
        "Pixie16LoadDSPParametersFromFile",
        "Pixie16SaveDSPParametersToFile",
        "Pixie16InitSystem",
    ]:
        getattr(fake, name).return_value = 0
    monkeypatch.setattr(SDK, "SDK", fake)
    return fake


def test_boot_module_returns_bool(ok_sdk, handler_list, tmp_path):
    files = []
    for name in ["com", "sp", "code", "var", "set.json"]:
        (tmp_path / name).write_text("")
        files.append(tmp_path / name)
    setting, com, sp, code, var = files[4], *files[:4]

    assert SDK.boot_module(setting, com, sp, code, var, 0) is True

    ok_sdk.Pixie16BootModule.return_value = -1
    with pytest.raises(SDK.BootError, match="error code -1"):
        SDK.boot_module(setting, com, sp, code, var, 0)


def test_boot_module_missing_firmware_raises(ok_sdk, handler_list, tmp_path):
    messages = []
    SDK.add_error_handler(messages.append)
    missing = tmp_path / "missing"

    with pytest.raises(SDK.BootError, match="cannot open firmware file"):
        SDK.boot_module(missing, missing, missing, missing, missing, 0)

    ok_sdk.Pixie16BootModule.assert_not_called()
    assert "cannot open firmware file" in messages[0]


def test_load_dsp_parameters_bad_path(ok_sdk, handler_list, tmp_path):
    messages = []
    SDK.add_error_handler(messages.append)

    assert SDK.load_dsp_parameters_from_file(tmp_path / "missing.json") is False
    (tmp_path / "wrong.txt").write_text("")
    assert SDK.load_dsp_parameters_from_file(tmp_path / "wrong.txt") is False
    assert len(messages) == 2
    ok_sdk.Pixie16LoadDSPParametersFromFile.assert_not_called()

    (tmp_path / "good.json").write_text("")
    assert SDK.load_dsp_parameters_from_file(tmp_path / "good.json") is True


def test_save_dsp_parameters_bad_path(ok_sdk, handler_list, tmp_path):
    messages = []
    SDK.add_error_handler(messages.append)

    assert SDK.save_dsp_parameters_as_json(tmp_path / "out.set") is False
    assert SDK.save_dsp_parameters_as_json(tmp_path / "no" / "out.json") is False
    assert len(messages) == 2
    ok_sdk.Pixie16SaveDSPParametersToFile.assert_not_called()

    assert SDK.save_dsp_parameters_as_json(tmp_path / "out.json") is True


def test_init_system_returns_bool(ok_sdk):
    assert SDK.init_system([2], verbose=False) is True


def _bits(value: int) -> list[bool]:
    return [bool(int(x)) for x in f"{value:032b}"]


@pytest.fixture
def write_sdk(monkeypatch):
    fake = mock.MagicMock()
    monkeypatch.setattr(SDK, "SDK", fake)
    return fake


@pytest.mark.parametrize("name", SDK.MODULE_BIT_PATTERN_PARAMETERS)
def test_write_module_parameter_bit_list(write_sdk, name, capsys):
    SDK.write_single_module_parameter(name, _bits(0b1011), 0)
    args = write_sdk.Pixie16WriteSglModPar.call_args.args
    assert args[1].value == 0b1011
    # a MagicMock return value must not be reported as an error
    assert capsys.readouterr().out == ""


@pytest.mark.parametrize(
    "value", [7, np.int64(7), np.uint32(7), np.array(7, dtype=np.uint32), 7.0]
)
def test_write_module_parameter_numpy_values(write_sdk, value):
    SDK.write_single_module_parameter("SLOW_FILTER_RANGE", value, 1)
    args = write_sdk.Pixie16WriteSglModPar.call_args.args
    assert args[1].value == 7
    assert args[2].value == 1


def test_write_module_parameter_IEEE(write_sdk):
    SDK.write_single_module_parameter("HOST_RT_PRESET", np.float64(2.5), 0)
    args = write_sdk.Pixie16WriteSglModPar.call_args.args
    assert SDK.converter_ulong_to_IEEE754(args[1]).value == 2.5


def test_write_module_parameter_rejects_bad_value(write_sdk):
    with pytest.raises(AssertionError):
        SDK.write_single_module_parameter("SLOW_FILTER_RANGE", [True, False], 0)


@pytest.mark.parametrize("name", SDK.CHANNEL_BIT_PATTERN_PARAMETERS)
def test_write_channel_parameter_bit_list(write_sdk, name):
    SDK.write_single_channel_parameter(name, _bits(0b110), 0, 3)
    args = write_sdk.Pixie16WriteSglChanPar.call_args.args
    assert args[1].value == 0b110
    assert args[3].value == 3


def test_write_channel_parameter_numpy_value(write_sdk):
    SDK.write_single_channel_parameter("TRIGGER_THRESHOLD", np.array(12.5), 0, 0)
    args = write_sdk.Pixie16WriteSglChanPar.call_args.args
    assert args[1].value == 12.5


def test_IEEE_conversion_roundtrip():
    for x in [0.0, 1.5, -3.25, 60.0]:
        as_int = SDK.converter_IEEE754_to_ulong(x)
        assert SDK.converter_ulong_to_IEEE754(as_int).value == x
        assert SDK.converter_ulong_to_IEEE754(as_int.value).value == x
    assert SDK.converter_IEEE754_to_ulong(1.0).value == 0x3F800000


def test_bits_to_int():
    assert SDK._bits_to_int(_bits(0xDEADBEEF)) == 0xDEADBEEF
    assert SDK._bits_to_int([True, False, True]) == 5


def _load(monkeypatch, sdk_path, main_process=True):
    """Run load_library() with `sdk_path` in the config file, expecting the mock."""
    monkeypatch.setattr(SDK.config, "get_sdk", lambda **kwargs: sdk_path)
    monkeypatch.setattr(SDK, "in_main_process", lambda: main_process)
    monkeypatch.setattr(SDK, "_stderr", SDK.Console(stderr=True, width=500))
    old = SDK.SDK
    try:
        assert SDK.load_library() is False
        assert SDK.is_mocked()
    finally:
        SDK.SDK = old


@pytest.mark.parametrize("kind", ["directory", "missing"])
def test_load_library_explains_a_library_that_is_not_there(
    monkeypatch, capsys, tmp_path, kind
):
    sdk_path = tmp_path if kind == "directory" else tmp_path / "libPixie16Api.so"
    _load(monkeypatch, str(sdk_path))
    err = capsys.readouterr().err
    assert str(SDK.config.inifile) in err
    assert str(sdk_path) in err
    assert "is a directory" in err if kind == "directory" else "does not exist" in err
    assert "[Libraries]" in err and SDK.SDK_REPOSITORY in err
    assert "mock mode" in err


def test_load_library_reports_why_a_configured_library_fails(
    monkeypatch, capsys, tmp_path
):
    sdk_path = tmp_path / "libPixie16Api.so"
    sdk_path.write_text("not a library")
    _load(monkeypatch, str(sdk_path))
    err = capsys.readouterr().err
    assert "cannot load the XIA library" in err and "mock mode" in err
    assert str(SDK.config.inifile) in err


@pytest.mark.parametrize("exists", [True, False])
def test_load_library_reports_only_in_the_main_process(
    monkeypatch, capsys, tmp_path, exists
):
    """The tasks of a pipeline import pixie16 again, they do not repeat the error."""
    sdk_path = tmp_path / "libPixie16Api.so"
    if exists:
        sdk_path.write_text("not a library")
    _load(monkeypatch, str(sdk_path), main_process=False)
    assert capsys.readouterr().err == ""


def test_load_library_is_quiet_without_a_configured_library(monkeypatch, capsys):
    _load(monkeypatch, None)
    assert capsys.readouterr().err == ""


def test_in_main_process():
    import multiprocessing

    assert SDK.in_main_process()
    with multiprocessing.get_context("spawn").Pool(1) as pool:
        assert pool.apply(SDK.in_main_process) is False


@pytest.mark.parametrize("quote", ["", '"', "'"])
def test_init_system_uses_log_directory_and_restores_cwd(monkeypatch, tmp_path, quote):
    import os
    from pathlib import Path

    seen = {}

    def fake_init(*args):
        seen["cwd"] = Path(os.getcwd())
        return 0

    monkeypatch.setattr(SDK.SDK, "Pixie16InitSystem", fake_init, raising=False)
    monkeypatch.setattr(
        SDK.config.config,
        "get",
        lambda section, key, fallback=None: f"{quote}{tmp_path}{quote}",
    )
    before = Path(os.getcwd())
    assert SDK.init_system([2])
    assert seen["cwd"] == tmp_path
    assert Path(os.getcwd()) == before


def test_init_system_restores_cwd_on_error(monkeypatch, tmp_path):
    import os

    def failing_init(*args):
        raise OSError("access violation")

    monkeypatch.setattr(SDK.SDK, "Pixie16InitSystem", failing_init, raising=False)
    monkeypatch.setattr(
        SDK.config.config, "get", lambda section, key, fallback=None: str(tmp_path)
    )
    before = os.getcwd()
    with pytest.raises(OSError):
        SDK.init_system([2])
    assert os.getcwd() == before


def test_init_system_missing_log_directory_warns(monkeypatch, capsys):
    monkeypatch.setattr(SDK.SDK, "Pixie16InitSystem", lambda *a: 0, raising=False)
    monkeypatch.setattr(
        SDK.config.config, "get", lambda section, key, fallback=None: "/no/such/dir"
    )
    assert SDK.init_system([2])
    assert "does not exist" in capsys.readouterr().err


class FakeModuleLibrary:
    """XIA's functions for the module information, as in different versions."""

    def __init__(self, layout=None, channels_in_first_call=0):
        self.channels_in_first_call = channels_in_first_call
        if layout is not None:

            def get_module_info(module, cfg):
                config = ctypes.cast(cfg, ctypes.POINTER(layout)).contents
                config.adc_bit_resolution = 14
                config.adc_sampling_frequency = 500
                config.number = module.value
                config.number_of_channels = 16
                config.revision = 15
                config.serial_number = 1240
                config.slot = 7
                return 0

            self.PixieGetModuleInfo = get_module_info

    def Pixie16ReadModuleInfo(self, module, rev, sn, adc_bits, adc_msps, num_channels):
        rev._obj.value = 15
        sn._obj.value = 1240
        adc_bits._obj.value = 14
        adc_msps._obj.value = 500
        num_channels._obj.value = self.channels_in_first_call
        return 0


@pytest.mark.parametrize(
    "library, expected",
    [
        (FakeModuleLibrary(), 0),  # before 3.3
        (FakeModuleLibrary(channels_in_first_call=16), 16),  # 3.3 to 3.5.1
        (FakeModuleLibrary(SDK._ModuleConfig36), 16),  # 3.6.0 to 4.0.0
        (FakeModuleLibrary(SDK._ModuleConfig41), 16),  # 4.1.0 and later
    ],
)
def test_read_module_info_number_of_channels(monkeypatch, library, expected):
    monkeypatch.setattr(SDK, "SDK", library)
    for module in (0, 1):
        assert SDK.read_module_info(module) == {
            "module": module,
            "serial number": 1240,
            "rev": 15,
            "adc_bits": 14,
            "adc_msps": 500,
            "num_channels": expected,
        }
