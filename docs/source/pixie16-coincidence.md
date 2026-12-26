# pixie16-coincidence

This program shows how the Pixie-16 finds coincidences between
channels, and lets you try different delays and windows before you use
them. It needs no hardware.

    pixie16-coincidence [<setting_filename>]

![Coincidence between channel 0 and 1](images/coincidence.png)

*The channels 0 and 1 are in coincidence and validated (green). The
trigger of channel 2 is too late (red).*

Click into the upper part of the plot to move the fast trigger of a
channel, and change the numbers on the right (in FPGA cycles) to change
the delays and windows. From top to bottom, the plot shows

- the fast trigger of each channel (black), and the same trigger delayed
  and stretched (orange),
- the coincidence trigger (blue): on while the triggers of at least
  *Multiplicity* channels overlap (two if you don't change it), and
- the validation: the coincidence trigger delayed and stretched (green).
  An event is recorded if its own delayed fast trigger (red) falls into
  this window.

If you give a settings file with a coincidence setup, on the command line
or from the menu, the program shows its channels and values instead.

Channels of neighboring modules are not shown.

To see the same logic with the data of a module, use the *Coincidence
Logic* tab of [pixie16-scope](pixie16-scope.md).

This program is still work in progress. Suggestions to improve it are
very welcome.
