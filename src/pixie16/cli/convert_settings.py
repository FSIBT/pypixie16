"""Convert an old binary .set settings file to .json settings and stats files.

Usage:
  pixie16-convert-settings FILENAME [MODULE ...] [options]
  pixie16-convert-settings -h | --help
  pixie16-convert-settings --version

Arguments:
  FILENAME   Name of the .set settings file to be converted
  MODULE     Modules to convert [default: 0]

Options:
  -h --help        Show this screen.
  --version        Show the version of pypixie16.
  --metadata=FILE  Copy the metadata (hardware information) from this
                   .json settings file; .set files do not contain it.

Example:
  pixie16-convert-settings my_settings.set 0 2 3

Writes my_settings.json (settings) and a separate stats .json file next
to the .set file and prints their names.
"""

import sys

from docopt import docopt

from pixie16.cli import version_text


def main(argv: list[str] | None = None) -> None:
    from pixie16.read.settings.old_settings_class import convert_old_settings

    commands = docopt(__doc__, argv=argv, version=version_text())

    filename = commands["FILENAME"]
    if not filename.endswith(".set"):
        print(f"Error: {filename} is not a .set file", file=sys.stderr)
        sys.exit(1)
    try:
        modules = [int(m) for m in commands["MODULE"]] or [0]
    except ValueError:
        print("Error: modules must be integers", file=sys.stderr)
        sys.exit(1)

    try:
        settings_file, stats_file = convert_old_settings(
            filename, modules, metadata_filename=commands["--metadata"]
        )
    except FileNotFoundError as e:
        print(f"Error: file not found: {e.filename}", file=sys.stderr)
        sys.exit(1)
    print(f"Wrote {settings_file} and {stats_file}")


if __name__ == "__main__":
    main()
