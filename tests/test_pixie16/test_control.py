import copy
from importlib.resources import files
import inspect
import json
from pathlib import Path
from unittest import mock

import numpy as np
import pytest

import pixie16
from pixie16.read import Settings


def test_setting_bits():
    number = 0
    start_bit = 16
    num_bits = 1
    value = 1
    result = pixie16.control._set_bits(number, start_bit, num_bits, value)
    assert result == 0b1_0000_0000_0000_0000

    number = 0
    start_bit = 2
    num_bits = 3
    value = 7
    result = pixie16.control._set_bits(number, start_bit, num_bits, value)
    assert result == 0b0_0000_0000_0001_1100


def test_masks():
    channels = [3, 4, 9]
    offset = 0

    result = pixie16.control._create_coincidence_masks(channels, offset)
    assert result == 0b0000_0010_0001_1000

    channels = [3, 4, 9]
    offset = 2

    result = pixie16.control._create_coincidence_masks(channels, offset)
    assert result == 0b0000_1000_0110_0000


def test_coincidence():
    settings = {
        "MultiplicitySelf": [4, 5, 9],
        "NrOfCoincidencesSelf": 2,
        "ChannelValidationSource": "coincidence",
    }

    result = pixie16.control._handle_coincidences(settings, 3)

    assert result["MultiplicityMaskL"][0] == 0b0000_0010_0011_0000
    assert len(result["MultiplicityMaskL"]) == 3
    assert result["MultiplicityMaskH"][0] == 0x0080_0000

    assert "MultiplicitySelf" not in settings
    assert "NrOfCoincidencesSelf" not in settings
    assert "ChannelValidationSource" not in settings


def test_coincidence_neighbors():
    # Table 3-7 of the Pixie-16 manual: MultiplicityMaskL[31:16] is the
    # right neighbor (threshold in MultiplicityMaskH[27:25]) and
    # MultiplicityMaskH[15:0] the left neighbor (threshold in [30:28])
    settings = {
        "MultiplicityLeft": [1],
        "MultiplicitySelf": [2],
        "MultiplicityRight": [3],
        "NrOfMultiplicities": 4,
        "NrOfCoincidencesLeft": 5,
        "NrOfCoincidencesSelf": 6,
        "NrOfCoincidencesRight": 7,
        "ChannelValidationSource": "multiplicity",
    }

    result = pixie16.control._handle_coincidences(settings, 1)

    low = result["MultiplicityMaskL"][0]
    high = result["MultiplicityMaskH"][0]
    assert low & 0xFFFF == 1 << 2  # self
    assert low >> 16 == 1 << 3  # right neighbor
    assert high & 0xFFFF == 1 << 1  # left neighbor
    assert (high >> 16) & 1 == 1  # multiplicity
    assert (high >> 17) & 0x1F == 4
    assert (high >> 22) & 0x7 == 6  # self
    assert (high >> 25) & 0x7 == 7  # right neighbor
    assert (high >> 28) & 0x7 == 5  # left neighbor
    assert high >> 31 == 0


def test_expand_values():
    tmp = "a"

    result = pixie16.control._expand_values(tmp, 3)
    assert result == ["a", "a", "a"]

    tmp = 1.1

    result = pixie16.control._expand_values(tmp, 4)
    assert result == [1.1, 1.1, 1.1, 1.1]

    tmp = 42

    result = pixie16.control._expand_values(tmp, 5)
    assert result == [42, 42, 42, 42, 42]


def test_expand_list():
    tmp = []

    result = pixie16.control._expand_list(tmp, 3)
    assert result == [[], [], []]

    tmp = [1, 2, 3]

    result = pixie16.control._expand_list(tmp, 3)
    assert result == [[1, 2, 3], [1, 2, 3], [1, 2, 3]]


def test_change_setting_from_dict_bit_parameter_two_modules():
    """Each module must get its own bit list computed from the bit name."""
    settings = {"channels": [(0, 0), (1, 0)], "Director": True}

    out = pixie16.control.change_setting_from_dict(settings, call_pixie=False)

    expected = [False] * 32
    expected[31 - 4] = True
    assert out == [
        ["module", "MODULE_CSRB", expected, 0],
        ["module", "MODULE_CSRB", expected, 1],
    ]
    # the second module must not reuse the list modified for the first one
    assert out[0][2] is not out[1][2]


def test_change_setting_from_dict_bit_parameter_two_modules_sdk(monkeypatch):
    """Module bit parameters are read and written per module."""
    current = {0: [False] * 32, 1: [True] * 32}
    fake_sdk = mock.MagicMock()
    fake_sdk.read_single_module_parameter.side_effect = (
        lambda name, module, convert_bit_pattern: list(current[module])
    )
    monkeypatch.setattr(pixie16.control, "SDK", fake_sdk)

    settings = {"channels": [(0, 3), (1, 5)], "SortEvents": False}
    # in mock mode the function is wrapped to run without the pixie16;
    # call the original to test the path that writes to the (fake) SDK
    inspect.unwrap(pixie16.control.change_setting_from_dict)(settings)

    calls = fake_sdk.write_single_module_parameter.call_args_list
    assert len(calls) == 2
    written = {c.args[2]: (c.args[0], c.args[1]) for c in calls}
    expected1 = [True] * 32
    expected1[31 - 12] = False
    assert written[0] == ("MODULE_CSRB", [False] * 32)
    assert written[1] == ("MODULE_CSRB", expected1)


def test_change_setting_from_dict_module_parameter_two_modules():
    settings = {"channels": [(0, 0), (0, 1), (1, 0)], "SLOW_FILTER_RANGE": 3}

    out = pixie16.control.change_setting_from_dict(settings, call_pixie=False)

    assert out == [
        ["module", "SLOW_FILTER_RANGE", 3, 0],
        ["module", "SLOW_FILTER_RANGE", 3, 1],
    ]


def test_change_setting_from_dict_channel_bit_parameter():
    settings = {"channels": [(0, 1), (1, 2)], "Polarity": ["positive", "negative"]}

    out = pixie16.control.change_setting_from_dict(settings, call_pixie=False)

    assert [x[1] for x in out] == ["CHANNEL_CSRA", "CHANNEL_CSRA"]
    assert [(x[3], x[4]) for x in out] == [(0, 1), (1, 2)]


def test_change_bit_parameter():
    bits = pixie16.control._change_bit_parameter("Director", True, [False] * 32)
    assert bits.index(True) == 31 - 4
    assert sum(bits) == 1

    bits = pixie16.control._change_bit_parameter("Polarity", "positive", [False] * 32)
    assert bits[31 - 5] is True
    assert sum(bits) == 1

    bits = pixie16.control._change_bit_parameter("Polarity", "negative", [True] * 32)
    assert bits[31 - 5] is False
    assert sum(bits) == 31

    bits = pixie16.control._change_bit_parameter(
        "RejectPileup", "pileup-only", [False] * 32
    )
    assert bits[31 - 15] and bits[31 - 16]
    assert sum(bits) == 2

    with pytest.raises(AssertionError):
        pixie16.control._change_bit_parameter("Director", "yes", [False] * 32)


@pytest.fixture
def real_control(monkeypatch):
    """A fresh copy of pixie16.control that is not mocked, with a fake SDK.

    In mock mode (no XIA library) pixie16/__init__.py replaces the
    SDK-calling functions in pixie16.control, so load an untouched copy.
    """
    import importlib.util

    spec = importlib.util.find_spec("pixie16.control")
    spec = importlib.util.spec_from_file_location("pixie16._control_copy", spec.origin)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    module.SDK = mock.MagicMock()
    monkeypatch.setattr(module.time, "sleep", lambda seconds: None)
    return module


def test_take_MCA_spectra_polls_module_numbers(real_control):
    real_control.SDK.check_run_status.return_value = False
    real_control.module_list = [2, 3, 4]

    real_control.take_MCA_spectra([(2, 0), (2, 5)], duration=10, verbose=False)

    polled = {c.args[0] for c in real_control.SDK.check_run_status.call_args_list}
    assert polled == {2}
    read = [c.args for c in real_control.SDK.read_histogram_from_module.call_args_list]
    assert read == [(2, 0), (2, 5)]


def test_take_list_mode_data_uses_modules(real_control, monkeypatch):
    calls = []

    def fake_fifo(check=True, threshold=64, modules=None):
        calls.append(list(modules))
        return [np.array([1, 2], dtype=np.uint32) for _ in modules]

    monkeypatch.setattr(real_control, "read_list_mode_fifo", fake_fifo)
    real_control.module_list = [2, 3, 4]

    out = real_control.take_list_mode_data(0.01, modules=[2, 3])

    assert calls and all(c == [2, 3] for c in calls)
    assert isinstance(out, dict)
    assert set(out) == {0, 1}
    assert all(len(v) % 2 == 0 and len(v) >= 2 for v in out.values())


def test_take_list_mode_data_progress(real_control, monkeypatch):
    updates = []

    class FakeProgress:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def add_task(self, description, total):
            return 1

        def update(self, task, **kwargs):
            updates.append(kwargs)

    times = iter([0.0, 1.0, 2.0, 3.0, 4.0, 5.0])
    monkeypatch.setattr(real_control.time, "time", lambda: next(times))
    monkeypatch.setattr(real_control, "Progress", FakeProgress)
    monkeypatch.setattr(
        real_control,
        "read_list_mode_fifo",
        lambda check=True, threshold=64, modules=None: [np.array([], np.uint32)],
    )

    real_control.take_list_mode_data(3.5, modules=[2])

    # progress is set to the elapsed time, not advanced by it
    assert all("advance" not in u for u in updates)
    assert [u["completed"] for u in updates] == [2.0, 4.0, 3.5]


def test_run_list_mode_too_many_files_does_not_exit(
    real_control, monkeypatch, tmp_path
):
    import datetime

    monkeypatch.setattr(
        real_control.config, "config_get_parameters", lambda *a, **k: tmp_path
    )
    day = tmp_path / datetime.datetime.today().strftime("%Y-%m-%d")
    day.mkdir()
    (day / f"{day.name}-pixie16-data999.bin").write_bytes(b"")

    real_control.run_list_mode(runtime=0)  # must not raise SystemExit

    real_control.SDK.start_list_mode_run.assert_not_called()
    assert len(list(day.iterdir())) == 1


def test_read_dummy_settings(real_control):
    settings = real_control.read_dummy_settings([0])
    assert len(settings) >= 1
    assert settings[0].get_by_name("PeakSample") is not None


@pytest.fixture
def crate(real_control):
    """A fake crate that saves and loads settings files like XIA's library."""
    with (files("pixie16") / "data" / "default.json").open() as f:
        crate = {"settings": json.load(f)}

    def save(filename):
        Path(filename).write_text(json.dumps(crate["settings"]))

    def load(filename):
        crate["settings"] = json.loads(Path(filename).read_text())

    real_control.SDK.save_dsp_parameters_as_json.side_effect = save
    real_control.SDK.load_dsp_parameters_from_file.side_effect = load
    return crate


def test_write_settings_does_not_change_anything(real_control, crate):
    before = copy.deepcopy(crate["settings"])

    real_control.write_settings(real_control.read_settings())
    assert crate["settings"] == before

    # a list of dictionaries as in the file
    real_control.write_settings(copy.deepcopy(before))
    assert crate["settings"] == before

    with real_control.temporary_settings():
        crate["settings"][0]["channel"]["input"]["OffsetDAC"] = [1] * 16
    assert crate["settings"] == before


def test_change_raw_setting_only_changes_that_setting(real_control, crate):
    expected = copy.deepcopy(crate["settings"])
    expected[0]["channel"]["input"]["PeakSample"][3] = 77
    expected[0]["channel"]["input"]["PeakSample"][5] = 78

    real_control.change_raw_setting_from_dict(
        {"channels": [(0, 3), (0, 5)], "PeakSample": [77, 78]}
    )
    assert crate["settings"] == expected


def test_change_raw_setting_offset_is_a_dac_value(real_control, crate):
    expected = copy.deepcopy(crate["settings"])
    expected[0]["channel"]["input"]["OffsetDAC"][3] = 40001

    real_control.change_raw_setting_from_dict(
        {"channels": [(0, 3)], "OffsetDAC": 40001}
    )
    assert crate["settings"] == expected


def test_offset_conversion_is_exact():
    settings = Settings()
    for dac in range(65536):
        assert settings.inverse_transform_offset(settings.transform_offset(dac)) == dac
    assert settings.inverse_transform_offset(-2) == 0
    assert settings.inverse_transform_offset(2) == 65535


def test_read_settings_error(real_control, monkeypatch, tmp_path):
    monkeypatch.setattr(real_control.tempfile, "tempdir", str(tmp_path))
    real_control.SDK.save_dsp_parameters_as_json.return_value = False

    with pytest.raises(pixie16.control.SettingsError, match="no run is active"):
        real_control.read_settings()

    real_control.SDK.load_dsp_parameters_from_file.assert_not_called()
    assert list(tmp_path.iterdir()) == []
