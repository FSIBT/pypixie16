# pixie16-daq

`pixie16-daq` is a window to take data with a [pipeline](pixie16-run.md):
it starts and stops the run and shows what each task of the pipeline is
doing. It is meant as the base for your own data acquisition program,
where you add your tasks and plots.

![Data acquisition with four tasks and a live spectrum](images/daq.png)

*The example below: a pipeline with four tasks and a live energy
spectrum. The data is recorded data that comes with pypixie16, so you
can run it without a Pixie-16.*

## The window

The top row has the buttons to start and stop a run, and the times to
take data. Times can be given in seconds or as, for example, `90m` or
`1h30m`.

**Run time**
: How long to take list-mode data.

**MCA Time**, **Traces Time**
: For programs that also take MCA spectra and traces before the
  list-mode data. The tasks that come with pypixie16 do not use them.

**Settings Mode**
: Selects the pipeline.

The button **Reboot Pixie** does nothing until your program connects it.

The table shows each task of the pipeline, in the order in which the
data moves through them:

| column | content |
| --- | --- |
| name | the name of the task |
| status | for example, running or stopped |
| cpu percent, memory | what the process of the task uses |
| queue length | data that waits for this task; if it keeps growing, the task is too slow |
| activity | green if the task reported something during the last seconds |
| Extra Info | everything else that the task reports |

## Your own program

On its own, `pixie16-daq` only has the mode *DummyData*. It replays
recorded data and is good to test the window, but its plot stays empty.
For real data, write a subclass of `pixie16.ui.DataAcquisition`:

- `on_mode_change` connects the tasks of the pipeline. Start with
  `TakeData` instead of `DummyData` to read a module; see
  {py:mod}`pixie16.pipeline.tasks` for all tasks,
- `create_plot_area` adds your plots, and
- `update_status` runs four times per second; use it to update them.

A task can report values with `report`. The window shows them in the
table, except those with a name that starts with `meta-`. The task that
reports `runtime`, in seconds, also moves the progress bar.

This is the complete program of the picture above:

```{literalinclude} examples/daq_with_spectrum.py
:language: python
```

Run it with

```console
$ uv run --with pypixie16 daq_with_spectrum.py
```
