"""Tests for reading old binary .set settings files.

The fixture pixie16-settings-binary.set holds the first two modules
(2 x 5120 bytes) of a real 24-module .set file. It was recovered from a
hex dump of that file (`xxd -g2 -c16` format, offsets and ASCII column
removed) that used to be in the repository as
tests/files/set/pixie16-settings.set, using
`tr -d ' \\n' < pixie16-settings.set | xxd -r -p`, which round-trips
exactly.
"""

import json
from pathlib import Path

import numpy as np
import pytest

from pixie16.read.settings.field_classes import calc_offset_voltage
from pixie16.read.settings.settings_class import Settings, Stats
from pixie16.read.settings.old_settings_class import (
    NumpyEncoder,
    OldSettings,
    convert_old_settings,
)

SET_FILE = (
    Path(__file__).parent.parent.parent
    / "files"
    / "set"
    / "pixie16-settings-binary.set"
)


@pytest.fixture
def set_file(tmp_path):
    """Copy of the .set fixture in a temporary directory.

    Conversions write .json files next to the .set file, so never use
    the fixture in place.
    """
    copy = tmp_path / "pixie16-settings.set"
    copy.write_bytes(SET_FILE.read_bytes())
    return copy


@pytest.fixture
def old_settings():
    return OldSettings(**OldSettings._from_file(SET_FILE, 0))


class TestOldSettings:
    def test_raw_values(self, old_settings):
        s = old_settings
        assert s["LiveTime"][9] == 59981879462
        assert s.FastGap[3] == 10
        assert s.Log2Ebin[3] == 4294967295
        assert s["CFDThresh"][0] == 120
        assert s["BLcut"][0] == 222
        assert s["BaselinePercent"][0] == 10
        assert s["TraceLength"][0] == 5000
        assert s["ExternDelayLen"][0] == 100

    def test_units(self, old_settings):
        s = old_settings
        livetime = s.get("LiveTime", channel=3, as_pint=True)
        cfd_delay = s.get("CFDDelay", channel=9, as_pint=True)
        trace_delay = s.get("TraceDelay", channel=3, as_pint=True)
        trace_length = s.get("TraceLength", channel=0, as_pint=True)
        ext_delay_length = s.get("ExternDelayLen", channel=0, as_pint=True)

        assert round(livetime.to("seconds").magnitude, 2) == 599.82
        assert cfd_delay.to("seconds").magnitude == 8e-8
        assert trace_delay.to("seconds").magnitude == 2e-7
        assert trace_length.to("seconds").magnitude == 1e-5
        assert ext_delay_length.to("seconds").magnitude == 1e-6

    def test_modules_differ(self):
        m0 = OldSettings._from_file(SET_FILE, 0)
        m1 = OldSettings._from_file(SET_FILE, 1)
        assert m0 != m1


class TestNumpyEncoder:
    @pytest.mark.parametrize(
        "value, expected",
        [
            (np.int16(3), 3),
            (np.uint64(2**40), 2**40),
            (np.float32(1.5), 1.5),
            (np.float64(2.5), 2.5),
            (np.bool_(True), True),
            (np.array([1, 2, 3]), [1, 2, 3]),
            (np.array([0.5, 1.5], dtype=np.float32), [0.5, 1.5]),
        ],
    )
    def test_numpy_types(self, value, expected):
        assert json.loads(json.dumps(value, cls=NumpyEncoder)) == expected

    def test_unknown_type(self):
        with pytest.raises(TypeError):
            json.dumps(object(), cls=NumpyEncoder)


class TestConvertOldSettings:
    def test_metadata_filename_as_path(self, set_file, tmp_path):
        metadata = {"hardware_revision": "F", "serial-num": 1234}
        metadata_file = tmp_path / "metadata.json"
        metadata_file.write_text(json.dumps([{"metadata": metadata}]))

        settings_filename, _ = convert_old_settings(
            set_file, [0], metadata_filename=metadata_file
        )

        with open(settings_filename) as f:
            data = json.load(f)
        assert data[0]["metadata"] == metadata

    @pytest.mark.parametrize(
        "name, settings_name, stats_name",
        [
            ("pixie16-settings.set", "pixie16-settings.json", "pixie16-stats.json"),
            ("run.set", "run.json", "run-stats.json"),
        ],
    )
    def test_output_files(self, tmp_path, name, settings_name, stats_name):
        set_file = tmp_path / name
        set_file.write_bytes(SET_FILE.read_bytes())

        settings_filename, stats_filename = convert_old_settings(set_file, [0, 1])

        assert Path(settings_filename) == tmp_path / settings_name
        assert Path(stats_filename) == tmp_path / stats_name

        with open(settings_filename) as f:
            settings = json.load(f)
        with open(stats_filename) as f:
            stats = json.load(f)

        assert len(settings) == 2
        assert settings[0]["channel"]["input"]["CFDThresh"][0] == 120
        assert settings[0]["module"]["input"]["ModNum"] == 0
        assert [s["module"] for s in stats] == [0, 1]
        assert round(stats[0]["live_time"][9], 2) == 599.82

    def test_settings_in_directory_name(self, tmp_path):
        """Only the file name is used to derive the stats file name."""
        directory = tmp_path / "settings"
        directory.mkdir()
        set_file = directory / "run.set"
        set_file.write_bytes(SET_FILE.read_bytes())

        settings_filename, stats_filename = convert_old_settings(set_file, [0])

        assert Path(settings_filename) == directory / "run.json"
        assert Path(stats_filename) == directory / "run-stats.json"

    def test_convert_twice(self, set_file):
        """A second conversion overwrites the files instead of appending."""
        convert_old_settings(set_file, [0])
        settings_filename, stats_filename = convert_old_settings(set_file, [0])

        with open(settings_filename) as f:
            assert len(json.load(f)) == 1
        with open(stats_filename) as f:
            assert len(json.load(f)) == 1


class TestSettingsFromSetFile:
    @pytest.mark.parametrize("module", [0, 1])
    def test_matches_converted_json(self, set_file, module):
        settings_json, _ = convert_old_settings(set_file, [0, 1])
        expected = Settings.from_file(settings_json, module)

        setting = Settings.from_file(set_file, module)

        assert isinstance(setting, Settings)
        assert setting.data == expected.data
        assert setting.data_raw == expected.data_raw
        assert setting.filename == set_file

    def test_modules(self, set_file):
        m0 = Settings.from_file(set_file, 0)
        m1 = Settings.from_file(set_file, 1)
        assert m0["channel"]["input"]["CFDThresh"][0] == 120
        assert m0.data_raw != m1.data_raw

    def test_does_not_write_files(self, set_file):
        Settings.from_file(set_file)
        Settings.from_file(str(set_file), 1)
        assert list(set_file.parent.iterdir()) == [set_file]

    def test_stats(self, set_file):
        stats = Stats.from_file(set_file, 0)
        assert isinstance(stats, Stats)
        assert round(stats["live_time"][9], 2) == 599.82
        assert stats["module"] == 0

    def test_unknown_suffix(self, tmp_path):
        with pytest.raises(ValueError, match="Unknown file type"):
            Settings.from_file(tmp_path / "settings.txt")


class TestOffsetVoltage:
    @pytest.mark.parametrize(
        "dac, voltage", [(0, -1.5), (16384, -0.75), (32768, 0.0), (49152, 0.75)]
    )
    def test_sdk_convention(self, dac, voltage):
        """XIA SDK: VOFFSET = 3.0 * (OffsetDAC / 65536 - 0.5)."""
        assert calc_offset_voltage(dac) == pytest.approx(voltage)
        assert Settings().transform_offset(dac) == pytest.approx(voltage)

    def test_old_and_new_settings_agree(self, set_file, old_settings):
        setting = Settings.from_file(set_file, 0)
        assert setting["channel"]["input"]["OffsetDAC"] == pytest.approx(
            list(old_settings.OffsetVoltage)
        )
