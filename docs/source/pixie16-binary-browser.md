pixie16-binary-browser
======================

A Qt-based program to show and explore the content of a binary file.

    pixie16-binary-browser [<filename>]

The program can be started on its own and a binary file can be loaded through the menu or a binary file can be specified on the command line. In the latter case, the program will parse the binary file and display a table of all the events showing all the available information for each event in the first tab.

Binary data tab
---------------

Displays all the events in a table. Furthermore, above the table a row of buttons will be added that can be used to show/hide certain channels. Below the table, some statistics are displayed, e.g. the number of events per channel and the file name.

![All events of a file in a table](images/binary-browser-data.png)

Trace tab
---------

You can select events in the first tab (hold Ctrl or Shift for several) and their traces are shown here, with a separate plot for each channel.

![Traces of seven events in two channels](images/binary-browser-traces.png)

MCA tab
-------

In the MCA tab, histograms of the energies for all events, again separated by channel, are plotted.

![Energy spectra of a simulated Na-22 source](images/binary-browser-mca.png)

Fast Trigger/Energy tab
-----------------------

This allows playing with the Pixie16 configuration settings, e.g. the FastTrigger Gap and Length, as well as the parameter for the energy. For this to work, the data must have traces enabled.
The program will use the events of the selected channel, sort them by energy and then pick 10 traces equally spaced in energy and using these traces calculate the 'energy' or 'fast trigger' traces and also show the threshold for triggering or `peaksample` where the energies are read out. This makes it relatively easy to optimize these values.

Filters tab
-----------

![A trace with the fast filter, the CFD, and the energy filter](images/binary-browser-filters.png)

Shows how the Pixie-16 processes the trace of a single event. Pick the channel and the event (the events of the channel that have a trace, in time order); an event selected in the "Binary data" tab is shown when switching to this tab. Below the raw trace, three panels show

- the fast filter with the trigger threshold (FastThresh/FastLength),
- the CFD (only if the CFD is on) with its zero line, and
- the energy filter with the point where the energy is taken.

All panels share the x axis, the samples (2 ns) of the raw trace, and each filter value is placed at the last sample that it uses, as on the FPGA. Solid vertical lines mark what we calculate (fast trigger, CFD zero crossing, energy sample point), dashed lines what the Pixie-16 reported. Each filter panel can be switched off.

The parameters of the filters are on the right, in the units of a settings file: FastLength, FastGap and TraceDelay in FPGA cycles (10 ns), the threshold in ADC units (TRIGGER_THRESHOLD of XIA's SDK, FastThresh = threshold × FastLength × 5), SlowLength, SlowGap and PeakSample in steps of 2<sup>SlowFilterRange</sup> FPGA cycles, tau in µs, CFDThresh, and the CFD parameters w, B, D and L (the defaults are the values the firmware of the 500 MHz modules uses; w comes from `CFDWeight` in the `[Firmware.default]` section of the config file, see [getting started](getting_started.md), 1 for XIA's firmware). As on the FPGA, a w that is a binary fraction, e.g. 5/16, is applied with shifts that round down (⌊x/4⌋ + ⌊x/16⌋). Changing a value updates the plots at once; the values are limited as XIA's SDK limits them. "External trigger" (FTRIGSEL in ChanCSRa) means the traces are aligned to a trigger from outside, so the Pixie-16 did not trigger on the trace.

The table below the plots compares the values the Pixie-16 reported for the event with the calculated ones:

- Fast trigger: the FPGA cycle of the trace where the fast filter reaches the threshold. With the CFD off, the Pixie-16 triggered in the cycle TraceDelay − 7.
- CFD zero crossing: with the CFD on, the trace is aligned to the CFD trigger in the FPGA cycle TraceDelay + FastLength + FastGap − 10, and the zero crossing is CFD_fraction/2 samples after its start.
- Energy sums: the trailing, gap and leading sums of the energy filter (Esum_trailing, Esum_gap, Esum_leading, if the data has them). The energy filter uses the fast trigger, also with the CFD on: the leading sum ends in the FPGA cycle fast trigger + (PeakSample + 1) × 2<sup>SlowFilterRange</sup>. The decimated clock of the energy filter is not aligned with the trace, so its points can start in any of the 2<sup>SlowFilterRange</sup> FPGA cycles; the table says for which one the sums are equal.
- Energy: calculated from those sums with the baseline of the trace before the trigger. The Pixie-16 uses its own running baseline, so the energies differ somewhat.

With the settings the data was taken with and the w of the firmware, the calculated and reported values agree for most events: on our data (500 MHz modules, SlowFilterRange 1; XIA's firmware with w = 1 and a custom one with w = 5/16), for most channels the CFD zero crossing within 0.01 samples, the fast trigger cycle (CFD off) and the energy sums for 85–100% of the events. With the wrong w almost no CFD zero crossing agrees. For small pulses (around 100 ADC units) the Pixie-16 often found the zero crossing one or more FPGA cycles earlier than we do, so channels with many small pulses agree for 72–85%; and in some runs channel 9 had only 70–85% of the fast triggers.

Settings files
--------------

The Settings menu loads the parameters of all channels from a settings file (`.set` or `.json`); "Reset to settings file" sets all channels back to them after changes. When a list-mode file `<name>-mod<N>.bin` is opened and `<name>.set` (or `<name>.json`) is next to it, as the GUIs save them, it is loaded automatically (for module N). ROOTS-binary also loads the settings a run started with when a run is opened.
