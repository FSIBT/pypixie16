"""Configuration management for PIXIE-16 system settings.

This module handles loading and managing configuration files that specify
system paths, firmware locations, and hardware parameters. It provides
platform-specific configuration directory handling and automatic migration
from legacy configuration locations.

Key Features
------------
- Cross-platform configuration directory management
- Automatic config file migration (appdirs -> platformdirs)
- Hardware firmware path validation
- SDK library path configuration
- Default settings management

Configuration Structure
-----------------------
The config.ini file should contain:

[Libraries]
sdk = <path to Pixie16Api.dll/library>

[Data]
datadir = <data output directory>

[Firmware.default]
ComFPGAConfigFile = <communication FPGA firmware>
SPFPGAConfigFile = <signal processing FPGA firmware>
DSPCodeFile = <DSP code file>
DSPVarFile = <DSP variable file>
SettingFile = <default module settings>
CFDWeight = <optional: CFD weight w of the firmware, default 1>
"""

import configparser
import os
from pathlib import Path
from typing import Union

import appdirs
import platformdirs
from dataclasses import dataclass, field

# move from appdirs to platformdirs
dirs_old = appdirs.AppDirs("PIXIE16")
inifile_old = Path(dirs_old.user_config_dir) / "config.ini"

dirs = platformdirs.AppDirs("PIXIE16")
inifile = dirs.user_config_path / "config.ini"

if inifile != inifile_old:
    if inifile_old.is_file() and not inifile.is_file():
        print(f"[INFO] moving config file to new location ({inifile}).")
        dirs.user_config_path.mkdir(parents=True, exist_ok=True)
        inifile_old.rename(inifile)
    elif inifile_old.is_file() and inifile.is_file():
        print(f"[INFO] found new and old inifile. Removing old one at {inifile_old}.")
        inifile_old.unlink()


config = configparser.ConfigParser()
config.read(inifile)


def config_get_parameters(section: str, name: str, verbose: bool = True) -> None | Path:
    """Retrieve a configuration parameter from the config file.

    Extracts and validates a configuration parameter from the specified
    section. Provides detailed error messages with examples if the
    parameter is not found.

    Parameters
    ----------
    section : str
        Configuration file section name (e.g., 'Libraries', 'Data').
    name : str
        Parameter name within the section.
    verbose : bool, default=True
        If True, print detailed error messages and examples.

    Returns
    -------
    Path or None
        Path object if parameter found and valid, None if missing.

    Notes
    -----
    Automatically strips quotes from path strings and converts to Path objects.
    """
    try:
        path_str = config.get(section, name).replace('"', "")
        path_str = path_str.replace("'", "")
        path = Path(path_str)
    except (configparser.NoOptionError, configparser.NoSectionError):
        path = None
        if verbose:
            print()
            print(f"No {name} found in {section}, please add it to {inifile}")
            print("   The file should contain something like:")
            print(f"       [{section}]")
            print(f"       {name} = <setting for {name}>")
            print()
            print("The file should contain the following sections and keys:")
            print("   [Libraries]")
            print("   sdk = <path to Pixie16Api.dll>")
            print("   [Data]")
            print("   datadir = <path where the data files should live>")
            print("   [Firmware.default]")
            print("   ComFPGAConfigFile = <path to syspixie16 firmware>")
            print("   SPFPGAConfigFile = <path to fippixie16 firmware>")
            print("   DSPCodeFile = <path to Pixie16DSP*.ldr>")
            print("   DSPVarFile = <path to Pixie16DSP*.var>")
            print("   SettingFile = <path to default setting file>")
            print()
    return path


class ConfigError(Exception):
    """Raised when the config file is missing required information."""


FIRMWARE_KEYS = [
    "ComFPGAConfigFile",
    "SPFPGAConfigFile",
    "DSPCodeFile",
    "DSPVarFile",
    "SettingFile",
]


def load_config(section_name: str) -> list[Path]:
    """Load firmware, etc setting that are defined in a section of the config file.

    Sections are defined with 'Firmware.<sectionname>'.

    Returns
    -------
    list[Path]
        Paths for ComFPGAConfigFile, SPFPGAConfigFile, DSPCodeFile,
        DSPVarFile and SettingFile (in this order).

    Raises
    ------
    ConfigError
        If the section or one of its keys is missing.
    """
    section = f"Firmware.{section_name}"
    if section not in config.sections():
        raise ConfigError(
            f"cannot find section [{section}] in the config file {inifile}"
        )
    # load new path to firmware
    paths = [config_get_parameters(section, key) for key in FIRMWARE_KEYS]

    missing = [key for key, path in zip(FIRMWARE_KEYS, paths) if path is None]
    if missing:
        raise ConfigError(
            f"section [{section}] in the config file {inifile} is missing: "
            + ", ".join(missing)
        )

    return paths


def cfd_weight(section_name: str = "default") -> float:
    """The CFD weight w of the firmware in a section of the config file.

    XIA's firmware of the 500 MHz modules uses w = 1; custom firmware
    can use another weight, set with the optional key CFDWeight of the
    section [Firmware.<section_name>], e.g. ``CFDWeight = 0.3125``. The
    list-mode data and settings files do not say which firmware took
    them.

    Returns
    -------
    float
        The weight, 1 if the section or the key is missing.

    Raises
    ------
    ConfigError
        If CFDWeight is not a positive number.
    """
    value = config.get(f"Firmware.{section_name}", "CFDWeight", fallback=None)
    if value is None:
        return 1.0
    try:
        weight = float(value)
    except ValueError:
        weight = -1.0
    if not weight > 0:
        raise ConfigError(
            f"CFDWeight in [Firmware.{section_name}] of {inifile} must be a"
            f" positive number, not {value!r}"
        )
    return weight


def list_firmware() -> None:
    """List all firmwars defined in the config file."""
    print(f"The config file used is: {inifile}")
    print("The following firmware definitions exists")
    names = []
    for section in config.sections():
        if not section.startswith("Firmware."):
            continue
        print(f"{section}")
        names.append(section[9:])
        for key in config[section].keys():
            print(f"   {key} = {config[section][key]}")
    print(
        f'Use only the name after the "." for the name of'
        f" the firmware: {', '.join(names)}"
    )


# handles returned by os.add_dll_directory; the directory stays in the DLL
# search path as long as the handle is not closed
_dll_directories = {}


def get_sdk(verbose: bool = True) -> str | None:
    """Return the path to XIA's SDK library from the config file.

    Also makes sure that libraries the SDK depends on can be found in
    the same directory. Returns None if no SDK is configured, and if
    `verbose`, explains how to set it.
    """
    sdk = config_get_parameters("Libraries", "sdk", verbose=verbose)
    if sdk is None:
        return None

    # make sure the library directory is in the path, so that we can find
    # dependencies, otherwise we get a "[WinError 126] The specified
    # module could not be found" error
    directory = str(sdk.parent)
    path = os.environ.get("PATH", "")
    if directory not in path.split(os.pathsep):
        os.environ["PATH"] = directory + os.pathsep + path if path else directory

    # on Windows PATH is not used to find DLL dependencies (Python >= 3.8)
    if hasattr(os, "add_dll_directory") and directory not in _dll_directories:
        try:
            _dll_directories[directory] = os.add_dll_directory(directory)
        except OSError:
            pass  # directory does not exist, loading the library will fail

    return str(sdk)


@dataclass
class LocalSettings:
    """
    Keep track of local mode and settings i.e. diagnostic MCA and traces, runtime
    """

    trace_time: float = 5
    mca_time: float = 30
    runtime: float = 60
    skip_mca: bool = False
    traces: bool = False
    modules: list[int] = field(default_factory=list)
    channels: list = field(default_factory=list)
