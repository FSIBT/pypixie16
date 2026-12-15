"""Change, read or load raw DSP settings directly on the pixie16.

Usage:
  pixie16-change-setting set [--slots <slots>] <name> <value> <module> <channel> <file> [<outfile>]
  pixie16-change-setting read [--slots <slots>] <name> <module> <file>
  pixie16-change-setting load [--slots <slots>] <file>
  pixie16-change-setting list
  pixie16-change-setting (-h | --help)
  pixie16-change-setting --version

Boots the pixie16 and loads the setting file <file> (.set or .json).

  set   changes the setting <name> to <value> for <channel> in <module>
        and optionally saves the new settings to <outfile> (.json)
  read  prints the value of <name> in <module>
  load  only loads <file> into the pixie16
  list  prints all valid setting names (no pixie16 needed)

<name> is a name as used in XIA's json setting files, e.g. PeakSample.
<value> is the raw value as stored in the DSP: it is not converted and
not checked by XIA's library, so invalid values can corrupt the data
stream. <module> is the module number (0, 1, ...), not the slot.
<channel> is a single channel (e.g. 3) or a range (e.g. 0-15).

Options:
  -h --help        Show this help.
  --version        Show the version of pypixie16.
  --slots <slots>  Comma separated slots of the pixie16 modules [default: 2]

"""

import sys
from pathlib import Path

from docopt import docopt

from pixie16.cli import version_text


def setting_names() -> list[str]:
    """Return all setting names that can be used for <name>."""
    from pixie16 import control

    settings = control.read_dummy_settings([0])[0]
    return sorted(set(settings.index) - set(settings.duplicate_keys))


def parse_channels(channel: str) -> list[int]:
    """Parse a channel number or a range like '0-15'."""
    if "-" in channel:
        start, stop = channel.split("-")
        return list(range(int(start), int(stop) + 1))
    return [int(channel)]


def main(argv: list[str] | None = None) -> None:
    commands = docopt(__doc__, argv=argv, version=version_text())

    if commands["list"]:
        for n in setting_names():
            print(n)
        return

    name = commands["<name>"]
    if name is not None and name not in setting_names():
        print(f"[Error] {name} is not a valid setting name, see 'list'.")
        sys.exit(1)

    try:
        slots = [int(x) for x in commands["--slots"].split(",")]
        module = int(commands["<module>"]) if commands["<module>"] else 0
        channels = parse_channels(commands["<channel>"] or "0")
        value = int(commands["<value>"]) if commands["<value>"] else None
    except ValueError as e:
        print(f"[Error] cannot parse command line: {e}")
        sys.exit(1)

    settingfile = Path(commands["<file>"])
    if not settingfile.is_file():
        print(f"[Error] cannot find setting file {settingfile}")
        sys.exit(1)

    outfile = Path(commands["<outfile>"]) if commands["<outfile>"] else None
    if outfile is not None:
        if outfile.suffix != ".json":
            print("[Error] <outfile> needs to end in .json")
            sys.exit(1)
        if outfile.exists():
            print(f"[Error] {outfile} exists already")
            sys.exit(2)

    # only import now, since importing pixie16 takes some time
    from pixie16 import control
    from pixie16.config import ConfigError
    from pixie16.C_library_sdk import BootError

    try:
        control.init_and_boot(modules=slots)
    except (ConfigError, BootError) as e:
        print(f"[Error] {e}")
        sys.exit(1)
    control.write_settings_from_file(settingfile)

    if commands["set"]:
        control.change_raw_setting_from_dict(
            {"channels": [(module, c) for c in channels], name: value}
        )
        if outfile is not None:
            control.save_settings_to_json(outfile)
    elif commands["read"]:
        settings = control.read_settings()
        print(f"Name: {name}")
        print(f"Module {module}: {settings[module].get_by_name(name)}")
    elif commands["load"]:
        print(f"Loaded setting file {settingfile}")

    control.exit_system()


if __name__ == "__main__":
    main()
