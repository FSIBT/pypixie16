pixie16-parameter-scan
======================

This program can be used to scan one or two parameters.

During the scan the program takes MCA spectra for a certain time and
plots either a 1d or 2d plot where the amplitude is the integral of
the MCA spectrum.

This can be used to easily find optimal values for certain parameters.

Usage:

    pixie16-parameter-scan [--slots <slots>] <settingfile> (<parameter> <module> <channel> <start> <stop> <step>)...
    pixie16-parameter-scan --list-parameters

Give one `<parameter> <module> <channel> <start> <stop> <step>` group
for a 1d scan and two groups for a 2d scan. `<module>` is the module
number (0, 1, ...), `--slots` lists the slots of the modules in the
crate (default: 2).

For time parameters (unit us in `--list-parameters`), start, stop and
step are given in ns. All other parameters, e.g. `TRIGGER_THRESHOLD`,
are used as given.

The plot, the settings and the statistics are saved in the current
directory.
