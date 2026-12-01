"""Tests for comparing two module settings."""

import copy
import json
from pathlib import Path

import pytest

from pixie16.read.settings.compare import (
    MISSING,
    compare_dict,
    compare_list,
    compare_module_setting,
)
from pixie16.read.settings.settings_class import Settings

SETTINGS_FILE = (
    Path(__file__).parent.parent.parent / "files" / "json" / "settings_file.json"
)


@pytest.fixture
def data():
    with open(SETTINGS_FILE) as f:
        return json.load(f)[0]


@pytest.fixture
def setting_a():
    return Settings.from_file(SETTINGS_FILE)


class TestCompareHelpers:
    def test_identical(self):
        assert (
            compare_dict({"a": [1, 2], "b": {"c": 3}}, {"a": [1, 2], "b": {"c": 3}}, "")
            == []
        )

    def test_value_difference(self):
        assert compare_dict({"a": {"b": [1, 2]}}, {"a": {"b": [1, 3]}}, "") == [
            ["/a/b[1]", 2, 3]
        ]

    def test_key_only_in_one_dict(self):
        assert compare_dict({"a": 1}, {}, "") == [["/a", 1, MISSING]]
        assert compare_dict({}, {"a": 1}, "") == [["/a", MISSING, 1]]

    def test_lists_of_different_length(self):
        assert compare_list([1], [1, 2], "/x") == [["/x[1]", MISSING, 2]]

    def test_different_types(self):
        assert compare_dict({"a": {"b": 1}}, {"a": 1}, "") == [["/a", {"b": 1}, 1]]


class TestCompareModuleSetting:
    def test_identical(self, setting_a, data, capsys):
        setting_b = Settings.from_dict(data)
        assert compare_module_setting(setting_a, setting_b, quiet=True) is False
        compare_module_setting(setting_a, setting_b)
        out = capsys.readouterr().out
        assert "Settings are identical" in out
        assert "settings_file.json" in out
        assert "not read from a file" in out

    def test_module_difference_is_printed(self, setting_a, data, capsys):
        data["module"]["input"]["CoincWait"] += 1
        setting_b = Settings.from_dict(data)

        assert compare_module_setting(setting_a, setting_b, quiet=True) is True
        compare_module_setting(setting_a, setting_b)
        assert "/module/input/CoincWait" in capsys.readouterr().out

    def test_channel_filter(self, setting_a, data, capsys):
        data["channel"]["input"]["BLcut"][1] += 1
        data["channel"]["input"]["BLcut"][12] += 1
        setting_b = Settings.from_dict(data)

        compare_module_setting(setting_a, setting_b, channels=[1])
        out = capsys.readouterr().out
        assert "/channel/input/BLcut[1]" in out
        assert "/channel/input/BLcut[12]" not in out

        compare_module_setting(setting_a, setting_b)
        out = capsys.readouterr().out
        assert "/channel/input/BLcut[1]" in out
        assert "/channel/input/BLcut[12]" in out

    def test_key_only_on_one_side(self, setting_a, data, capsys):
        b = copy.deepcopy(data)
        del b["module"]["input"]["CoincWait"]
        b["module"]["input"]["NewParameter"] = 3
        setting_b = Settings.from_dict(b)

        assert compare_module_setting(setting_a, setting_b, quiet=True) is True
        compare_module_setting(setting_a, setting_b)
        out = capsys.readouterr().out
        assert "/module/input/CoincWait" in out
        assert "/module/input/NewParameter" in out
        assert "<missing>" in out

    def test_raw(self, setting_a, data):
        setting_b = Settings.from_dict(data)
        assert (
            compare_module_setting(setting_a, setting_b, quiet=True, raw=True) is False
        )
