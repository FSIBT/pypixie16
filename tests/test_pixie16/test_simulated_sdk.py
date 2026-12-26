"""Run pixie16.control with XIA's library and its simulated modules.

Needs version 4.1.0 or later of XIA's PixieSDK (used with 5.3.0), but no hardware. Set
PIXIE16_SIMULATION_SDK to the path of the library to run it, e.g.

    PIXIE16_SIMULATION_SDK=/path/to/libPixie16Api.so pytest tests/test_pixie16/test_simulated_sdk.py

The simulation has no firmware and takes no data, so this tests the
calls of the library, not the physics.
"""

from importlib.resources import files
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import textwrap

import pytest

LIBRARY = os.environ.get("PIXIE16_SIMULATION_SDK")

pytestmark = pytest.mark.skipif(
    not LIBRARY, reason="set PIXIE16_SIMULATION_SDK to XIA's library to run"
)

# pixie16 loads the library when it is imported and the library keeps its
# state, so this runs in its own process, with its own config file
SCRIPT = textwrap.dedent(
    """
    import json
    from pathlib import Path

    import appdirs
    import platformdirs

    class Dirs:
        user_config_path = Path.cwd()
        user_config_dir = str(Path.cwd())

    appdirs.AppDirs = platformdirs.AppDirs = lambda *args, **kwargs: Dirs

    from pixie16 import C_library_sdk, control

    assert not C_library_sdk.is_mocked()

    def channel_settings():
        return control.read_settings()[0].to_raw()["channel"]["input"]

    out = {}
    control.init([2], offline_mode=True)
    control.boot()
    out["info"] = C_library_sdk.read_module_info(0)

    channels = [(0, 1), (0, 2)]
    control.change_setting_from_dict(
        {"channels": channels, "ENERGY_RISETIME": 0.4, "ENERGY_FLATTOP": 0.2}
    )
    out["before"] = channel_settings()
    control.change_raw_setting_from_dict({"channels": channels, "PeakSample": [4, 8]})
    out["after"] = channel_settings()

    control.adjust_offsets()
    control.unset_sync_mode()
    control.empty_all_fifos()
    out["runs"] = []
    for start in (control.start_list_mode_run, control.start_histogram_run):
        start()
        active = control.check_run_status()
        control.read_list_mode_fifo(check=False)
        control.read_histograms(channels)
        control.get_stats()
        try:
            control.read_settings()
            error = ""
        except C_library_sdk.SettingsError as e:
            error = str(e)
        control.end_run()
        out["runs"].append([active, error, control.check_run_status()])
    out["end"] = channel_settings()
    control.exit_system()
    Path("out.json").write_text(json.dumps(out))
    """
)


@pytest.fixture(scope="module")
def result(tmp_path_factory):
    path = tmp_path_factory.mktemp("simulation")
    # the simulation uses these names for its firmware
    for name in ["sys.bin", "fippi.bin", "dsp.ldr", "dsp.var"]:
        (path / name).write_text("not used")
    shutil.copy(files("pixie16") / "data" / "default.json", path / "settings.json")
    (path / "config.ini").write_text(
        textwrap.dedent(
            f"""
            [Libraries]
            sdk = {Path(LIBRARY).absolute()}
            [Firmware.default]
            ComFPGAConfigFile = sys.bin
            SPFPGAConfigFile = fippi.bin
            DSPCodeFile = dsp.ldr
            DSPVarFile = dsp.var
            SettingFile = settings.json
            """
        )
    )
    (path / "script.py").write_text(SCRIPT)
    process = subprocess.run(
        [sys.executable, "script.py"],
        cwd=path,
        env={
            **os.environ,
            "PIXIE_DISABLE_SYSTEM_FIRMWARE": "1",
            "PYTHONPATH": str(Path(str(files("pixie16"))).parent),
        },
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert process.returncode == 0, process.stdout + process.stderr
    return json.loads((path / "out.json").read_text())


def test_module_info(result):
    assert result["info"]["num_channels"] == 16
    assert result["info"]["serial number"] > 0


def test_raw_setting_changes_nothing_else(result):
    expected = result["before"]
    # the library calculated other values from the energy filter
    assert expected["PeakSample"][1:3] != [4, 8]
    expected["PeakSample"][1:3] = [4, 8]
    assert result["after"] == expected


def test_runs(result):
    for active, error, active_after_end in result["runs"]:
        assert active
        assert "no run is active" in error
        assert not active_after_end


def test_raw_setting_is_still_set_after_the_runs(result):
    assert result["end"]["PeakSample"] == result["after"]["PeakSample"]
