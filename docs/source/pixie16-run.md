# Taking data

Pypixie16 provides several ways to take data.

Normally, the following steps need to be taken:

- initialize using {any}`pixie16.control.init_and_boot`; it raises
  `pixie16.control.BootError` if booting fails (see
  [Errors and running without hardware](pixie16-errors.md))
- change settings (see previous section)
- set run time {any}`pixie16.control.set_run_time`
- take histogram or list mode data using {any}`pixie16.control.start_histogram_run` or
  {any}`pixie16.control.start_list_mode_run`
- for list mode runs: have a for loop to check runtime and status and download and save data. Pypixie16 also provides {any}`pixie16.control.run_list_mode` and {any}`pixie16.control.take_list_mode_data` for this use case.
- for histograms one can also use {any}`pixie16.control.take_MCA_spectra`
- save settings and stats using {any}`pixie16.control.save_settings_to_json` and {any}`pixie16.control.save_stats_to_json`
- end the run {any}`pixie16.control.end_run`
- finally one can also exit the system completely using {any}`pixie16.control.exit_system`

It is worth browsing {py:mod}`pixie16.control` to see what other functions are provided to make this easier.
Examples can be seen in the programs, for example, in `pixie16.cli.parameter_scan`

## More complex scenarios

If the data needs to be operated on while taking data, for example,
to find the events that belong to a coincidence, or to generate
custom plots in live mode, pypixie16 provides data
pipelines in {py:mod}`pixie16.pipeline`. Here, single tasks can be defined and put together into a
data pipeline. Data moves from one task to the next and
each task runs in a separate process to parallelize operation and to
not slow down the rate at which data is taken.

[pixie16-daq](pixie16-daq.md) is a window for such a pipeline, with a
complete example that you can run without a Pixie-16.

Pypixie16 already comes with some tasks in {py:mod}`pixie16.pipeline.tasks`. These include:

* taking data
* providing dummy data from a file (no Pixie-16 needed), this is useful for debugging
* saving data to disk in larger chunks
* convert list mode data to python structures
* sort events by time and add a UTC time stamp from the local computer



