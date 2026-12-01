"""Tests for the ctypes wrapper around XIA's SDK (no hardware needed)."""

import subprocess
import sys
import textwrap
from unittest import mock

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


def test_every_sdk_function_is_safe_in_mock_mode():
    result = subprocess.run(
        [sys.executable, "-c", MOCK_CALLS],
        capture_output=True,
        text=True,
        timeout=120,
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
    assert SDK.boot_module(setting, com, sp, code, var, 0) is False


def test_boot_module_missing_firmware_does_not_exit(ok_sdk, handler_list, tmp_path):
    messages = []
    SDK.add_error_handler(messages.append)
    missing = tmp_path / "missing"

    assert SDK.boot_module(missing, missing, missing, missing, missing, 0) is False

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
