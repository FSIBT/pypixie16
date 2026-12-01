"""Tests for reading old binary .set settings files.

The fixture pixie16-settings-binary.set holds the first two modules
(2 x 5120 bytes) of tests/files/set/pixie16-settings.set, which is a
hex dump of a real 24-module .set file in `xxd -g2 -c16` format (with
offsets and the ASCII column removed). It was converted back with
`tr -d ' \\n' < pixie16-settings.set | xxd -r -p`, which round-trips
exactly.
"""

import json
from pathlib import Path

import numpy as np
import pytest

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

    def test_convert_twice(self, set_file):
        """A second conversion overwrites the files instead of appending."""
        convert_old_settings(set_file, [0])
        settings_filename, stats_filename = convert_old_settings(set_file, [0])

        with open(settings_filename) as f:
            assert len(json.load(f)) == 1
        with open(stats_filename) as f:
            assert len(json.load(f)) == 1
