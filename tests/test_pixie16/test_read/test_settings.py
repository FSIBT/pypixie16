import copy
import json
from pathlib import Path

import pytest

import pixie16


@pytest.fixture
def setting():
    return pixie16.read.Settings.from_file(
        Path(__file__).parent.parent.parent / "files" / "json" / "settings_file.json"
    )


@pytest.fixture
def stats():
    return pixie16.read.Stats.from_file(
        Path(__file__).parent.parent.parent / "files" / "json" / "stats_file.json"
    )


class TestSettings:
    def test_standard_access(self, setting):
        assert setting["channel"]["input"]["BLcut"][0] == 223
        assert setting["channel"]["input"]["BLcut"][1] == 242

    def test_flat_access(self, setting):
        assert setting.get_by_name("BLcut")[0] == 223
        assert setting.get_by_name("BLcut")[1] == 242

    def test_setting_value(self, setting):
        setting["channel"]["input"]["BLcut"][0] = 2
        assert setting["channel"]["input"]["BLcut"][0] == 2

    def test_setting_by_flat_access(self, setting):
        setting.set_by_name("BLcut", list(range(16)))
        assert setting["channel"]["input"]["BLcut"][0] == 0
        assert setting["channel"]["input"]["BLcut"][4] == 4


class TestStats:
    def test_standard_access(self, stats):
        assert stats["real_time"][0] == 1.0
        assert stats["real_time"][1] == 2.0

    def test_flat_access(self, stats):
        assert stats.get_by_name("real_time")[0] == 1.0
        assert stats.get_by_name("real_time")[1] == 2.0


class TestFromDict:
    @pytest.fixture
    def data(self):
        path = Path(__file__).parent.parent.parent / "files" / "json"
        with open(path / "settings_file.json") as f:
            return json.load(f)[0]

    def test_input_not_modified(self, data):
        original = copy.deepcopy(data)
        pixie16.read.Settings.from_dict(data)
        assert data == original

    def test_twice_from_same_dict(self, data):
        first = pixie16.read.Settings.from_dict(data)
        second = pixie16.read.Settings.from_dict(data)
        assert first.data == second.data
        assert first.data_raw == second.data_raw == data

    def test_same_as_from_file(self, data, setting):
        assert pixie16.read.Settings.from_dict(data).data == setting.data


class TestDuplicateKeys:
    def test_duplicates_found(self, setting):
        for name in ["adc_bits", "adc_msps", "rev", "version"]:
            assert name in setting.duplicate_keys
        assert "BLcut" not in setting.duplicate_keys

    @pytest.mark.parametrize("name", ["rev", "version"])
    def test_get_by_name_refuses_ambiguous(self, setting, name):
        with pytest.raises(KeyError, match="ambiguous.*metadata/dsp/"):
            setting.get_by_name(name)

    def test_set_by_name_refuses_ambiguous(self, setting):
        with pytest.raises(KeyError, match="ambiguous"):
            setting.set_by_name("rev", 1)

    def test_unique_metadata_name(self, setting):
        assert setting.get_by_name("serial-num") == (setting["metadata"]["serial-num"])

    def test_unknown_name(self, setting):
        with pytest.raises(KeyError):
            setting.get_by_name("does-not-exist")

    def test_synthetic(self):
        s = pixie16.read.SettingsBase.from_dict(
            {"a": {"x": 1, "y": 2}, "b": {"x": 3, "z": {"y": 4}}, "w": 5}
        )
        assert s.duplicate_keys == ["x", "y"]
        assert s.get_by_name("w") == 5
        with pytest.raises(KeyError, match="a/x, b/x"):
            s.get_by_name("x")
