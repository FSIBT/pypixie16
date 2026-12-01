"""Tests for reading old binary .set settings files.

The fixture pixie16-settings-binary.set holds the first two modules
(2 x 5120 bytes) of tests/files/set/pixie16-settings.set, which is a
hex dump of a real 24-module .set file in `xxd -g2 -c16` format (with
offsets and the ASCII column removed). It was converted back with
`tr -d ' \\n' < pixie16-settings.set | xxd -r -p`, which round-trips
exactly.
"""

from pathlib import Path

import pytest

from pixie16.read.settings.old_settings_class import OldSettings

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
