pixie16-convert-settings
========================

Converts an old binary `.set` settings file to the `.json` format used
by newer versions of XIA's software and by pypixie16.

Usage:

    pixie16-convert-settings FILENAME [MODULE ...] [--metadata=FILE]

`MODULE` lists the modules to convert (default: module 0). The program
writes the settings to a `.json` file with the same name next to the
`.set` file, and the statistics to a separate stats file: `settings` in
the name is replaced by `stats` (`run-settings.set` gives
`run-stats.json`), otherwise `-stats` is appended (`run.set` gives
`run-stats.json`). Existing files are overwritten.

`.set` files do not include the metadata (mostly hardware information)
of a `.json` settings file. Use `--metadata=FILE` to copy it from an
existing `.json` settings file.

Example:

    pixie16-convert-settings my_settings.set 0 2 3

The same conversion is available in Python as
`pixie16.read.settings.old_settings_class.convert_old_settings`, and
`read_old_settings` returns the converted settings without writing any
files. `Settings.from_file` also reads `.set` files directly.
