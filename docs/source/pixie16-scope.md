# pixie16-scope

`pixie16-scope` is the easiest way to work with a Pixie-16 module. It
is a live oscilloscope and spectrum viewer: it boots the module, starts
a run, and shows traces, energy spectra, the trigger and energy filters,
and the coincidence logic as the data comes in. You can tune the channel
parameters while you watch their effect, and you can replay recorded
binary files without any hardware.

![Energy histograms in pixie16-scope](images/scope-histogram.png)

*All pictures show simulated data, replayed from a binary file: a Na-22
source between two NaI detectors. The large peaks are the 511 keV
photons, the small ones at the right the 1275 keV photons.*

## Starting the scope

```
pixie16-scope [--slot <N>] [--channels <list>] [--dummy]
```

`--slot <N>`
: Physical slot of the module in the PXI crate (default: 2).

`--channels <list>`
: Comma-separated channels to display, e.g. `--channels 0,1,4`
  (default: all 16).

`--dummy`
: Run without hardware. Use this to replay binary files or to try out
  the interface.

To talk to a module, pypixie16 needs to know where XIA's library and
the firmware are; see [Getting started](getting_started.md) for the
`config.ini` file. If the module cannot be booted, the scope offers to
continue in dummy mode.

### Trying it without hardware

With [uv](https://docs.astral.sh/uv/), you do not even need to install it:

```console
$ uvx --from pypixie16 pixie16-scope --dummy
```

Start the scope with `--dummy`, click **Load** in the *Binary File
Loader* panel, choose a list-mode `.bin` file (for example
[this one](https://github.com/FSIBT/pypixie16/raw/main/tests/files/traces/RUN-2026-12-11-00013-binary-2026-12-11-20-02-37-with-cfd-mod0.bin)
with 160 events and their traces), and press **Start**. The file is replayed as if the data came from a module.
*Replay Rate* sets the event rate. If the display cannot keep up, the
replay slows down instead of dropping events, so the histograms always
contain every event in the file. **Redo** replays the file again.

## The window

The top bar holds the **Mode** selector (List Mode or MCA Mode),
**Start**, **Stop**, **Clear**, and the run status (rate and number of
events of a run with a module; both stay 0 for a file). The right-hand panel has the binary file loader, the channel
selection, and the collapsible **Parameter Controls**. The status bar at
the bottom shows the results of parameter changes and errors. If a call
to XIA's library fails, the error is shown there in red.

### List Mode

In list mode the module sends every event with its timestamp, energy and
(optionally) the recorded waveform. There are four tabs.

#### Histogram

Live energy spectra for all displayed channels, as in the picture at the
top. Set the range and number of bins, switch to a log scale, or subtract
background (*BG Sub*).

**FWHM** opens a window to fit peaks and check the energy resolution. Add
a region with **Add ROI**, drag its edges over a peak in the spectrum, and
click **Fit**:

![Fit of the 511 keV peak of channel 0](images/scope-fwhm.png)

![Window with the results of the fit](images/scope-fwhm-window.png)

The mean and the width of the peak are given in bins of the histogram.

#### Raw Traces

The most recent waveforms of all displayed channels overlaid, so you can
check the baseline, the pulse shape, the gain and the trace length and
delay at a glance. *Max Traces* sets how many are shown; *Time Alignment*
can align them on a reference channel.

![Raw traces](images/scope-raw-traces.png)

#### Single Channel Analysis

One channel at a time, with the fast trigger filter, the energy filter
and the CFD calculated from the trace and overlaid with their thresholds.
Markers show where the filters trigger and where the energy is taken.
This is the place to tune the filter settings. *Trace Replay* steps
through recorded traces one by one.

![Single channel analysis with trigger, energy and CFD filters](images/scope-single-channel-analysis.png)

*Persistence* accumulates many traces into an image that shows the jitter
and the spread of pulse shapes. Here one can see the 511 keV and 1275 keV
photons as two bands:

![Persistence of 1447 traces](images/scope-persistence.png)

#### Coincidence Logic

The trigger logic chain of two channels A and B, calculated from their
traces and timestamps, with histograms (gray) of when each signal fires:

- The fast trigger of each channel is delayed by *FT BP Delay* and
  stretched to *FT BP Length*. There is a coincidence if both overlap, so
  the two events can be up to *FT BP Length* apart.
- The coincidence opens the validation window, *Chan Trig Stretch* long.
- An event is validated if its own fast trigger, delayed by *External
  Delay*, falls into this window. If the delay is too short, only the
  later of the two channels is validated; if the window is too short, only
  the earlier one.

The line above the plot shows how many events are in coincidence and how
many are validated. Use it to set up timing windows and delays, then write
them with **Apply to Hardware**. **Export Timing** saves the coincidences
that were found (channels, timestamps, time differences and whether each
event is validated). A new setting starts new statistics and removes the
coincidences found so far.

![Coincidence logic between two channels](images/scope-coincidence-logic.png)

### MCA Mode

In MCA mode the module builds the energy histograms on board (up to 32k
bins per channel) and the scope reads them out regularly. This needs
much less bandwidth than list mode, but there are no individual events
or traces.

![MCA mode with the parameter controls](images/scope-mca.png)

*Bins* combines the bins of the module into fewer ones for the display.

## Changing parameters

Open **Parameter Controls** on the right (see the last picture). Choose the module and channel,
then edit the values on the tabs *Trigger*, *Energy*, *Timing*,
*Traces*, *CFD*, *QDC* and *Hardware*. Nothing is written until you click
**Apply to Channel**. The scope then:

1. stops the run if one is active (the module only accepts new
   parameters while it is stopped),
2. writes the parameters of the current tab only, so values on the
   other tabs are not changed by accident,
3. reads them back from the module and shows the values it accepted
   (the module may round or limit them),
4. restarts the run, if it was running before.

**Read HW** reloads the values from the module. **Save Preset** and
**Load Preset** store and restore the parameters of a channel as JSON,
**From File** writes a whole settings file to the module, and
**Defaults** fills in the default values (they are only written after
**Apply to Channel**).

Some things to keep in mind:

- The trigger threshold is compared with the output of the fast
  filter, not with the pulse height. The module also caps it,
  depending on the filter settings. Check the value that was read back.
- Keep the filters shorter than the trace: as a rule of thumb,
  2 × TRIGGER_RISETIME + TRIGGER_FLATTOP < TRACE_LENGTH / 2.
- Changing TRACE_LENGTH or TRACE_DELAY clears the trace buffers, since
  old and new traces cannot be combined.

## Saving data

**Save Data** saves the current histograms (MCA mode) or the buffered
list-mode data and traces as NumPy `.npz` files. **Save Settings** sets
where data is stored: the data directory, whether to create
subdirectories, and whether to add timestamps to file names. The scope
also saves the buffered data every 30 seconds to a cache in the data
directory, so a crash does not lose everything; **Clear Cache** removes
it.

## For developers

The scope lives in `pixie16.ui.scope`. The
[maintainer guide](https://github.com/FSIBT/pypixie16/blob/main/src/pixie16/ui/scope/MAINTAINER_GUIDE.md)
and the
[architecture notes](https://github.com/FSIBT/pypixie16/blob/main/src/pixie16/ui/scope/SCOPE_ARCHITECTURE.md)
explain how it is built, the parameters in detail, and the design
decisions (for example, why all calls into XIA's library happen on the
GUI thread).
