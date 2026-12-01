pixie16-change-setting
======================

Reads or changes single raw DSP settings directly on a module, without
a GUI. This is useful in scripts, or to check a value quickly.

Usage:

    pixie16-change-setting set [--slots <slots>] <name> <value> <module> <channel> <file> [<outfile>]
    pixie16-change-setting read [--slots <slots>] <name> <module> <file>
    pixie16-change-setting load [--slots <slots>] <file>
    pixie16-change-setting list

Each command except `list` boots the modules (in the slots given by
`--slots`, default 2) and loads the settings file `<file>` (`.set` or
`.json`):

`set`
: changes the setting `<name>` to `<value>` for `<channel>` in
  `<module>`, and optionally saves the new settings to `<outfile>`
  (`.json`).

`read`
: prints the value of `<name>` in `<module>`.

`load`
: only loads `<file>` into the modules.

`list`
: prints all valid setting names (no hardware needed).

`<name>` is a name as used in XIA's json settings files, e.g.
`PeakSample`. `<module>` is the module number (0, 1, ...), not the slot,
and `<channel>` is a single channel (e.g. `3`) or a range (e.g. `0-15`).

```{warning}
`<value>` is the raw value as stored in the DSP. It is neither converted
nor checked by XIA's library, so invalid values can corrupt the data
stream. For settings in physical units (e.g. µs), use
`pixie16.control.change_setting_from_dict` or `pixie16-scope` instead.
```
