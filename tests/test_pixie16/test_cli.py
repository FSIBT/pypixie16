"""Smoke tests for the command line programs."""

import pytest

from pixie16.cli import live_coincidence


def test_live_coincidence_not_available(capsys):
    with pytest.raises(SystemExit) as e:
        live_coincidence.main([])
    assert e.value.code == 1
    assert "not available yet" in capsys.readouterr().err


def test_scope_slot_and_channels(monkeypatch):
    import sys
    from unittest import mock

    import pixie16.ui
    from pixie16.cli import scope

    app_class = mock.Mock()
    qapp = mock.Mock()
    qapp.return_value.exec.return_value = 0
    monkeypatch.setattr(pixie16.ui, "PixieScopeApp", app_class)
    monkeypatch.setattr(pixie16.ui, "QApplication", qapp)
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)

    with pytest.raises(SystemExit) as e:
        scope.main(["--dummy", "--slot", "5", "--channels", "1, 2"])

    assert e.value.code == 0
    app_class.assert_called_once_with(dummy_mode=True, physical_slot=5, channels=[1, 2])


def test_scope_defaults(monkeypatch):
    import sys
    from unittest import mock

    import pixie16.ui
    from pixie16.cli import scope

    app_class = mock.Mock()
    qapp = mock.Mock()
    qapp.return_value.exec.return_value = 0
    monkeypatch.setattr(pixie16.ui, "PixieScopeApp", app_class)
    monkeypatch.setattr(pixie16.ui, "QApplication", qapp)
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)

    with pytest.raises(SystemExit):
        scope.main([])

    app_class.assert_called_once_with(
        dummy_mode=False, physical_slot=2, channels=list(range(16))
    )


def test_binary_browser_import_does_not_parse_argv(monkeypatch, capsys):
    import importlib
    import sys

    monkeypatch.setattr(sys, "argv", ["pytest", "--unknown-option"])
    import pixie16.cli.binary_browser as binary_browser

    importlib.reload(binary_browser)  # must not raise SystemExit

    with pytest.raises(SystemExit) as e:
        binary_browser.main(["does-not-exist.bin"])
    assert e.value.code == 1
    assert "Cannot find file" in capsys.readouterr().out


def test_create_variable_list(monkeypatch, tmp_path):
    import sys

    monkeypatch.setattr(sys, "argv", ["pytest", "--unknown-option"])
    from pixie16 import create_variable_list  # must not parse sys.argv

    var_file = tmp_path / "dsp.var"
    var_file.write_text("0x0004a000 ModNum\n0x0004a001 ModCSRA\n0x0004a003 HostIO\n")
    monkeypatch.chdir(tmp_path)

    create_variable_list.main([str(var_file)])

    namespace = {}
    exec((tmp_path / "variables.py").read_text(), namespace)
    assert namespace["settings"] == {
        "ModNum": [0, 1],
        "ModCSRA": [1, 2],
        "HostIO": [3, 16],
    }


def _entry_points():
    import tomllib
    from pathlib import Path

    pyproject = Path(__file__).parents[2] / "pyproject.toml"
    scripts = tomllib.loads(pyproject.read_text())["project"]["scripts"]
    return scripts


@pytest.mark.parametrize("name", sorted(_entry_points()))
def test_entry_point_help(name):
    import os
    import subprocess
    import sys

    module, function = _entry_points()[name].split(":")
    code = f"from {module} import {function}; {function}()"
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    result = subprocess.run(
        [sys.executable, "-c", code, "--help"],
        capture_output=True,
        text=True,
        timeout=120,
        env=env,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Usage:" in result.stdout
    assert name in result.stdout


@pytest.mark.parametrize(
    "module", ["change_setting", "live_coincidence", "convert_settings"]
)
def test_new_cli_help(module, capsys):
    import importlib

    main = importlib.import_module(f"pixie16.cli.{module}").main
    with pytest.raises(SystemExit) as e:
        main(["--help"])
    assert e.value.code in (None, 0)
    assert "Usage:" in capsys.readouterr().out


def test_convert_settings(tmp_path, capsys):
    import json
    import shutil
    from pathlib import Path

    from pixie16.cli import convert_settings

    source = (
        Path(__file__).parent.parent / "files" / "set" / "pixie16-settings-binary.set"
    )
    setfile = tmp_path / "old.set"
    shutil.copy(source, setfile)

    convert_settings.main([str(setfile), "0", "1"])

    assert "Wrote" in capsys.readouterr().out
    settings = json.loads((tmp_path / "old.json").read_text())
    assert len(settings) == 2
    stats_files = [f for f in tmp_path.glob("*.json") if f.name != "old.json"]
    assert len(stats_files) == 1


@pytest.mark.parametrize(
    "args", [["missing.set"], ["settings.json"], ["missing.set", "x"]]
)
def test_convert_settings_bad_input(args, tmp_path, monkeypatch, capsys):
    from pixie16.cli import convert_settings

    monkeypatch.chdir(tmp_path)
    with pytest.raises(SystemExit) as e:
        convert_settings.main(args)
    assert e.value.code == 1
    assert "Error" in capsys.readouterr().err


CLI_MODULES = [
    "binary_browser",
    "change_setting",
    "coincidence",
    "convert_settings",
    "live_coincidence",
    "parameter_scan",
    "pixie_daq",
    "scope",
]


@pytest.mark.parametrize("module", CLI_MODULES)
def test_cli_help_is_ascii(module):
    """Help text must print on any console encoding.

    On Windows with Python < 3.15, output to a pipe uses the ANSI code
    page (e.g. cp1252), so characters like "μ" crash --help.
    """
    import importlib

    doc = importlib.import_module(f"pixie16.cli.{module}").__doc__
    assert doc is not None
    assert doc.isascii(), [c for c in doc if not c.isascii()]


def test_scan_units_are_ascii():
    from pixie16 import scan

    units = {unit for _, unit, _ in scan.PARAMETERS}
    assert all(unit.isascii() for unit in units), units


@pytest.mark.parametrize(
    "name",
    [
        "binary_browser",
        "change_setting",
        "coincidence",
        "convert_settings",
        "live_coincidence",
        "parameter_scan",
        "pixie_daq",
        "scope",
    ],
)
def test_version(name, monkeypatch, capsys):
    import importlib
    import sys

    import pixie16

    module = importlib.import_module(f"pixie16.cli.{name}")
    monkeypatch.setattr(sys, "argv", [name, "--version"])
    with pytest.raises(SystemExit) as e:
        module.main()
    assert not e.value.code
    assert capsys.readouterr().out.strip() == pixie16.cli.version_text()


@pytest.mark.parametrize(
    ("value", "backend"), [("1", "Python fallback"), ("", "Rust extension")]
)
def test_version_text_names_the_backend(value, backend, monkeypatch):
    import pixie16
    from pixie16.read.list_mode import columnar

    pytest.importorskip("pixie16._native")
    monkeypatch.setenv("PIXIE16_PURE_PYTHON", value)
    monkeypatch.setattr(columnar, "BACKEND", columnar._load_backend()[0])
    text = pixie16.cli.version_text()
    assert text == f"pypixie16 {pixie16.__version__} ({backend})"
