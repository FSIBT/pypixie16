# Changelog
All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project tries to adhere to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [5.1.1] - 2026-12-27

### Fixed
- A config file that sets the sdk to a directory or to a file that does not exist
  gives a clear error: it names the config file and the path, says to set `sdk` in
  `[Libraries]` to the file of the library, and links to XIA's PixieSDK. pixie16
  still uses mock mode then
- The tasks of a pipeline no longer repeat the error about a missing library for each
  task on Windows and macOS; only the main process prints it

## [5.1.0] - 2026-12-26

### Added
- Tests with the simulated modules of XIA's PixieSDK 4.1.0 and later, see
  `tests/test_pixie16/test_simulated_sdk.py`. pypixie16 works with version
  5.3.0 there; it is not tested with a real module yet

### Fixed
- `control.read_settings` raises `SettingsError` if XIA's library cannot save
  the settings, for example during a run with PixieSDK 4.1.0 and later. It
  was a confusing `JSONDecodeError`
- `control.change_raw_setting_from_dict`, `control.write_settings` and
  `control.temporary_settings` lost the offsets (`OffsetDAC`) of all channels:
  they were written in Volts instead of DAC values, so XIA's library set most
  offsets to the lowest value. `control.adjust_offsets` corrected this if it
  was called afterwards
- `C_library_sdk.read_module_info` returns the number of channels also with
  version 3.6.0 and later of XIA's PixieSDK, where it was 0
- pixie16-scope, *Coincidence Logic* tab:
  - *Apply to Hardware* wrote the backplane delay to `FastTrigBackplaneEna`,
    a bit mask of the triggers that are sent to the neighboring modules. It
    now writes `FtrigoutDelay`. If you used it with a delay other than 0,
    check `FastTrigBackplaneEna` in your settings
  - Every coincidence was shown as validated. The tab now follows the
    manual: an event is validated if its fast trigger, delayed by *External
    Delay*, falls into the validation window
  - Two events are in coincidence if their stretched triggers overlap (*FT BP
    Length*) and not if they are less than 1000 ns apart
  - Only the later one of two events was shown in coincidence
  - Each event was counted six times
  - *Export Timing* never had data, and saved data always had 0 coincidences
  - The current settings showed a backplane length of 0
  - Errors after zooming or after changing the channels
- pixie16-coincidence: *Multiplicity* had no effect. It is the number of
  channels needed for a coincidence, and is read from a settings file
- pixie16-coincidence: the fields showed 1 at the start, but the plot used 10
- pixie16-coincidence: a settings file with channels of a neighboring module
  in `MultiplicityMaskL` failed to load

### Changed
- pixie16-scope: the *Coincidence Logic* tab starts with settings that
  validate both channels, and shows how many events are in coincidence and
  validated. The field *Validation Window* is gone, since the module has no
  such setting
- The processes of a pipeline have the name of their task in tools such as
  `ps`, for example `pixie16-LoadFiles`

### Removed
- `TracesPlotter.enable_enhanced_coincidence_analysis()` and four `update_...`
  functions for trigger settings, which used widgets that do not exist

## [5.0.0] - 2026-12-23

List-mode data is decoded into one array per field by a new columnar
decoder, written in Rust with a numpy fallback. `read_list_mode_data`
is about 600 times faster (about 2 GB/s instead of 3 MB/s) and needs
much less memory. See the new documentation page "Reading list-mode
data". The pipeline tasks pass tables of events (pyarrow.Table)
between processes instead of lists of `Event` objects, which makes
`LoadFiles` about 100 times faster. The trace filters in `pixie16.analyze`
return outputs aligned with the trace and find the CFD trigger and the
energy as the Pixie-16 does, and the binary browser shows them for
each event.

### Breaking changes
- `read_list_mode_data` returns compact dtypes instead of int64/object
  columns: `channel`, `crate`, `slot` are uint8, `timestamp` and
  `ext_timestamp` uint64 (ns), `energy` uint16, the energy and QDC sums
  uint32, `baseline` float32, and `CFD_error`, `pileup`, `trace_flag`
  bool
- Fields an event does not have are null (`pd.NA`, nullable dtypes such
  as `UInt32`) instead of -1, and columns that no event has (energy
  sums, QDC sums, external timestamp, trace) are left out; the
  `chunk_timestamp` column was removed
- The `trace` column holds Arrow `large_list<uint16>` values instead of
  numpy arrays; use the new `pixie16.read.traces(data, channel=...)` to
  get a 2-D numpy array
- `read_list_mode_data` checks that all events of a channel have the
  same header and event length and raises `CorruptDataError` if not;
  pass `check_consistency=False` to read files with different settings
  in one call. The hint about files in the wrong order is now part of
  the error message instead of being printed
- Removed `read_list_mode_data_as_events` and `sort_events_by_channel`,
  and the deprecated `buffer_size` argument. Use `read_list_mode_data`
  (with `max_events=` instead of `max_size=`) and group with pandas, e.g.
  `data.groupby("channel")`
- The old per-event reader was removed: `Event`, `ListModeDataReader`,
  `FileReader`, `StreamReader`, `EmptyError`, `LeftoverBytesError`,
  `events_from_files_generator`, `check_header`, `VALID_HEADER_LENGTHS`,
  the `unpack_*` helpers and the module
  `pixie16.read.list_mode.list_mode_data_reader`. Use
  `read_list_mode_data` or `decode_files` for files and `StreamDecoder`
  for data that arrives in pieces; the header fields of the events are
  columns. `msgspec` is no longer a dependency
- The pipeline tasks `LoadFiles`, `ConvertToEvents`, `PickSingleModule`,
  `SortEvents` and `GatherEvents` send `pyarrow.Table`s (with the
  columns of `StreamDecoder`; `ConvertToEvents` a dictionary
  module → table) instead of lists of `Event` objects. `SortEvents`
  adds a `chunk_timestamp` column (Unix time in s). Tasks that read the
  events need to work on the table, e.g. `table.column("energy")`, or
  convert it with `table.to_pylist()` or `table.to_pandas()`
- `LoadFiles` sends tables of `batch_size` events (default 50 000
  instead of 1 000); `buffer_size` is ignored. A partial event at the
  end of the last file is still skipped, but now with a warning
- `LiveDataReader` calls table callbacks (`add_table_callback`) with a
  pyarrow.Table of the new events instead of one callback per `Event`;
  `add_event_callback` and the `initial_buffer_size` argument were
  removed
- `plot.filter_events`, `plot.CFD` and `plot.energy_sums` take the
  DataFrame from `read_list_mode_data` instead of a list of events
- `data_rate_from_file` and `data_rate_per_channel_from_file` bin by
  whole seconds with integer arithmetic, which is exact for large
  timestamps
- The trace filters in `pixie16.analyze` return outputs with the length
  of the input trace, aligned with it sample by sample, so they can be
  plotted on top of the trace; points that cannot be calculated are
  NaN. Before, the outputs were shorter and started at the first point
  that could be calculated. The filters are causal, as on the FPGA
  (manual eq. 3-1), so the padding is on the left:
  - `calculate_filter` (and the fast filter of `calculate_CFD` and
    `compute_fast_trigger_validation`): the first
    (2L+G-1)·5·2^filter_range samples are NaN
  - `calculate_CFD`: eq. 3-5 at position k, which uses the samples
    k-B-D to k+L, is placed at k+L, the last sample it uses (this is
    also where the Pixie-16 puts the zero crossing); the first B+D+L
    samples are NaN
  - `compute_energy_filter` and `compute_three_sums`: in FPGA cycles,
    with the length of the FPGA trace; each value covers 2^R FPGA
    cycles and the first (2L+G-1)·2^R are NaN (unless a short trace
    was padded with the baseline)
- `compute_fast_trigger_validation` returns `trigger_indices` and
  `baseline_stats["first_trigger_offset"]` in samples of the input
  trace; `trigger_indices_fpga` and `baseline_index` are unchanged.
  The `trigger_pos` of `compute_energy_filter` is the FPGA cycle of the
  input trace where the energy is sampled; `energy_values` are
  unchanged
- `calculate_CFD` finds the CFD trigger like the Pixie-16: the search
  for the zero crossing starts at the FPGA cycle of the fast trigger
  (the first sample where the fast filter is at FF_threshold, which
  should be FastThresh/FastLength) minus `FF_delay` samples, and the
  trigger is the first crossing from positive to negative after the
  CFD reached `CFD_threshold`. The default `FF_delay` is 5 (one FPGA
  cycle); `None` means the default. Before, the search started Lf+Gf
  FPGA cycles before the fast trigger and took the first crossing
  after the CFD was above the threshold. On our data (500 MHz module,
  FastLength 2 and 10), the zero crossing is now the one the Pixie-16
  reported (to 0.01 samples) for 90 to 96% of the events per channel;
  with FastLength 10 the hardware often takes a later crossing than the
  first one after the pulse starts, which the old search found. The
  CFD time is in the units of `t`
- `compute_energy_filter` samples the energy at the decimated point
  P+1 after the decimated point of the trigger, where P is the
  PeakSample of the Pixie-16; before it used P-1, two energy steps
  earlier. With PeakSample from the settings file the energies match
  the ones the Pixie-16 reported best (SlowFilterRange 1, PeakSample 3,
  11 and 76); for channel 9 (PeakSample 3) the rms difference drops
  from 340 to 190 (energies of about 14000)

### Added
- `--version` for all command line tools: prints the version of pypixie16
  and whether the Rust extension or the Python fallback decodes the data
  (`pixie16.cli.version_text()`)
- `pixie16.analyze.expected_trigger_index` gives the sample of a trace
  where the trigger is, from TraceDelay and whether the CFD was on
  (manual section 4.2.3.9, page 77). On data with the CFD off, the
  fast filter crossed the threshold exactly 7 FPGA cycles
  (`FAST_TRIGGER_LATENCY`) before TraceDelay, for FastLength 2 and 10.
  With the CFD on (pass `fast_length` and `fast_gap`), the zero
  crossing of `calculate_CFD` is in the FPGA cycle TraceDelay +
  FastLength + FastGap - 10 (`CFD_TRIGGER_OFFSET`), at the position
  CFD_fraction/2 samples after its start
- `pixie16.analyze.CFD_PARAMETERS_500MHZ`: the fixed CFD parameters w,
  B, D and L of the 500 MHz modules (manual table 3-4), the defaults of
  `calculate_CFD`
- `pixie16.analyze.default_peak_sample` gives the PeakSample that XIA's
  SDK sets for PeakSep and SlowFilterRange
- `pixie16.read.decode`, `decode_files` and `StreamDecoder` decode words,
  files and data that arrives in pieces into numpy arrays, a pyarrow
  Table or a DataFrame; `pixie16.read.traces` and `take_traces` extract
  traces
- `CorruptDataError.offset` gives the position of the bad event, and
  the message names the file
- `PartialEventWarning` when the last file ends with an incomplete event
- `pixie16.pipeline.UnixTime` turns the timestamps of a run into Unix
  times, following clock resets (used by `SortEvents`)
- `pixie16.group.Grouper` groups time-sorted hits into coincidences,
  table by table, in Rust (about 100 million hits/s) with a pure-Python
  fallback; it returns the rows of each group and the same statistics
  as the ROOTS groupers
- `pixie16.read.BACKEND` says whether the Rust extension or the numpy
  fallback is used; `PIXIE16_PURE_PYTHON=1` forces the numpy fallback
- Wheels with the compiled extension (abi3, Python 3.11 and later) for
  Linux (manylinux and musllinux, x86_64 and aarch64), Windows (x86_64
  and arm64) and macOS (arm64, and x86_64 for macOS 10.12 and newer),
  and a pure-Python wheel for other platforms. Building from source
  needs a Rust toolchain for the extension; without one, pypixie16
  installs with the numpy fallback
- pixie16-binary-browser: a "Filters" tab shows the fast filter, the CFD
  and the energy filter of one event below its trace, aligned sample by
  sample, with the fast trigger, the CFD zero crossing and the energy
  sample point marked. Each panel can be hidden, and the filter
  parameters (FastLength, FastGap, threshold, TraceDelay, SlowLength,
  SlowGap, SlowFilterRange, PeakSample, tau, CFD on/off, CFDThresh and
  the CFD parameters w, B, D and L) can be changed, limited as XIA's SDK
  does. The tab shows what the Pixie-16 reported for the event (fast
  trigger, CFD time, energy sums and energy) next to the calculated
  values: with the settings of the data and the w of the firmware, the
  CFD zero crossing (within 0.01 samples), the fast trigger and the
  energy sums agreed for 85-100% of the events of most channels of our
  data (72-85% for channels with many small pulses, where the Pixie-16
  often found the CFD zero crossing a cycle earlier)
- pixie16-binary-browser: the Settings menu loads the parameters of all
  channels from a settings file (.set or .json) and resets them to it
  ("Reset to settings file"). A settings file next to the data is
  loaded when the data is opened: `<name>.json` or `<name>.set` for
  `<name>-mod<N>.bin`, and `<run>-settings-<time>[-<label>].json` for
  ROOTS' `<run>-binary-<time>[-<label>]-mod<N>.bin`
- The config file can give the CFD weight w of a firmware
  (`CFDWeight` in a `[Firmware.<name>]` section, read with
  `pixie16.config.cfd_weight`; default 1, XIA's firmware). The binary
  browser and the scope use the one of `[Firmware.default]`: our custom
  firmware uses w = 5/16, and with w = 1 almost no CFD time of its data
  agreed
- A small sample of list-mode data with traces (CFD on and off) and its
  settings, of a 500 MHz module with the custom firmware, in
  tests/files/traces; the tests compare the analysis with what the
  Pixie-16 reported for it

### Changed
- The binary browser and the scope's file replay use the new decoder
- pixie16-binary-browser: the "Fast Trigger/CFD" tab is now called "Fast
  Trigger/Energy"; its unused CFD inputs and its unused CFD calculation
  (`update_CFD`) were removed (the CFD is in the new "Filters" tab)
- The SDK limits of the filter parameters and
  `settings_to_channel_parameters` moved from the scope to
  `pixie16.ui.filter_settings`, which does not need Qt, so that the
  binary browser can use them; the scope modules still provide them
- `SortEvents` works on whole tables (vectorized); the results are the
  same as before
- `PrintData` prints the number of events for tables
- The documentation dependencies are a `docs` dependency group (install
  with `uv sync --group docs`, needs Python 3.13 or newer) instead of
  the `docs` extra
- A task that has to wait for a busy next task first sends its pending
  report, so the pipeline shows how far it got
- Tasks send a table cut from a larger table as a compact copy
  (`pixie16.pipeline.task.compact_table`): pickle sent each slice with
  the buffers of the whole table, so `LoadFiles` sent every batch with
  its whole decoded block (about 20 times the data)
- Chains that start with `LoadFiles` limit the messages queued between
  their tasks (`Task.HIGH_WATER_MARK`, 4 for `LoadFiles`), so
  `LoadFiles` waits when the next task falls behind instead of
  buffering the whole run: 1.3 GB instead of 18 GB of memory for a
  470 MB run, at the same speed. Live chains keep ZMQ's default
- Faster startup on Python 3.15+ only: modules that are not always
  needed are imported when they are first used (`__lazy_modules__`,
  PEP 810); older versions ignore this and import them as before.
  Lazy are `pixie16.ui` (Qt and the GUI modules), `pixie16.scan` and
  `pixie16.plot` (matplotlib), pandas in the readers, and each GUI in
  `pixie16.ui`, so a program only loads the GUI it opens. The
  list-mode decoder in `pixie16.read` and the modules that the pipeline
  tasks use when they run (pyarrow, the decoder, `pixie16.control`) are
  lazy as well, so a program that does not read data does not load
  pyarrow. On 3.15, `import pixie16` takes 0.09 s instead of 0.48 s
- `pixie16.ui` exports only the GUIs (`BinaryApp`, `CoincidenceApp`,
  `DataAcquisition`, `PixieScopeApp`) and `QApplication`, instead of
  every name of the GUI modules
- The scope's FWHM analysis imports scipy and lmfit when it runs, on all
  Python versions, which saves about 0.25 s when the scope starts
- `Pipeline.connect` no longer waits 0.1 s per task when there are no
  tasks from an earlier chain to clean up
- Waiting and finished tasks handle control messages at once instead
  of after up to 0.1 s; quitting a pipeline of four tasks takes 0.01 s
  instead of 0.6 s
- The trace filters in `pixie16.analyze` (`calculate_filter`,
  `calculate_CFD`, `compute_energy_filter`, `compute_three_sums`) and
  `pixie16.plot.find_sums` compute their window sums from cumulative
  sums instead of summing each window in a Python loop. The results are
  the same; the energy filter and the three sums are about 25 times
  faster, `calculate_CFD` about 3 times. The scope's calculated-energy
  mode needs about 0.06 ms per event instead of 0.33 ms; padding short
  traces no longer uses `np.pad`, which took 25 us per call
- The scope's spectrum histograms each channel once per redraw; with
  auto-scale it used to histogram the displayed channels twice
- `GatherData` keeps a running count of the bytes it holds per module
  instead of adding up the sizes of all buffered pieces for each new
  piece
- The binary browser, the scope (traces, calculated energies,
  coincidence logic) and `plot.CFD` plot the aligned filter outputs
  directly on the time axis of the trace and no longer shift them by
  their own offsets. In the scope, the fast trigger marker is at the
  threshold crossing (it was moved back by (L+G/2)·5 samples), the
  peak sample marker and the energy L-G-L windows are where the energy
  is sampled, and the CFD is calculated from the trace instead of from
  the fast filter. The calculated energies are the same, except for
  traces that are too short for the energy filter, which no longer get
  an energy from the baseline padding beyond the end of the trace
- `plot.CFD` draws the fast filter threshold at FastThresh/FastLength:
  the filter is normalised by FastLength, while the Pixie-16 compares
  FastThresh with the sums
- The scope calculates the CFD with the firmware parameters
  (`CFD_PARAMETERS_500MHZ`) instead of using CFDDelay as the weight w,
  and with the fast filter threshold of the channel instead of a fixed
  100
- The scope compares the fast filter with 5 × TRIGGER_THRESHOLD
  (= FastThresh/FastLength) for the fast trigger, the CFD, the
  calculated energies, the coincidence logic and the threshold line;
  it used TRIGGER_THRESHOLD, which XIA's SDK also divides by the 5 ADC
  samples per FPGA cycle, so it triggered at a 5 times lower threshold
- The scope sets the peak sample of the energy filter from its L and G
  (`default_peak_sample`) instead of from EMIN
- `compute_energy_linearity` reports that it cannot fit constant
  energies instead of dividing by zero
- A task that failed once no longer turns a finished pipeline back to
  PANICKING when its error or status report arrives after the last
  task reported FINISHED

### Fixed
- `calculate_CFD` applies a CFD weight w that is a binary fraction as
  the FPGA does, with shifts that round down (w = 5/16 gives
  floor(x/4) + floor(x/16)); w = 1 is unchanged. Without the rounding
  the CFD times of data with w = 5/16 were off by up to 0.2 samples for
  small pulses
- `MultiplicityLeft` and `MultiplicityRight` were written into the
  wrong halves of the multiplicity masks: following Table 3-7 of the
  manual, the right neighbor goes into `MultiplicityMaskL[31:16]` and
  the left neighbor into `MultiplicityMaskH[15:0]` (the thresholds were
  already in the right place). Only coincidences with neighboring
  modules were affected
- `set_defaults_for_module` used `CFDDelay` 8 (read as 8 us, which the
  SDK clamps to 63 cycles) and energy filter times below the SDK
  minimum; the defaults are now 0.08 us for `CFDDelay`, 0.04 us for
  `ENERGY_RISETIME` and 0.08 us for `ENERGY_FLATTOP`
- Settings files: `AutoTau` is read as a float (like `PreampTau`), and
  the units of `PeakSep` (slow filter cycles), `QDCLen0-7` and
  `FtrigoutDelay` (FPGA cycles) are given; the unit of `CFDThresh` was
  misspelled
- The scope converted ENERGY_RISETIME and ENERGY_FLATTOP to FPGA cycles
  but used them as steps of the decimated energy filter, and kept
  SlowFilterRange at 1. It now reads SlowFilterRange (module parameter
  or settings file) and uses SlowLength = round(µs × 100 /
  2^SlowFilterRange) as XIA's SDK does (0.2 µs with SlowFilterRange 1
  gave 20 steps instead of 10), and the PeakSample of a settings file
  where it belongs to the same filter. ENERGY_L/ENERGY_G (SlowLength and
  SlowGap) and the times are kept in step in the parameter panel
- Input limits of the scope follow XIA's SDK: the energy filter times
  depend on SlowFilterRange (SlowLength ≥ 2, SlowGap ≥ 3, sum ≤ 127
  steps), TRIGGER_THRESHOLD × FastLength × 5 stays below 65535
  (FastThresh is 16 bits), CFDScale is at most 7, and CFDDelay and
  CFDThresh are at least 1
- `get_fast_trigger_index` triggers when the filter reaches the
  threshold (>=), like `calculate_CFD`, instead of only when it goes
  above it; on list-mode data this gave the reported trigger in 3
  events that > missed

## [4.0.0] - 2026-12-01

This release adds `pixie16-scope`, a live oscilloscope and spectrum
viewer, and a rewritten multiprocessing pipeline with the `pixie16-daq`
GUI. The list-mode reader is about four times faster. The repository
moved to GitHub, and tests now run on Linux, Windows and macOS. Many
bugs were fixed; see below.

### Breaking changes
- Booting raises `BootError` (also `control.BootError`) if a firmware file
  is missing or XIA's library reports an error; 3.1.0 exited on a
  missing firmware file and ignored boot errors from the library. See
  the new documentation page "Errors and running without hardware"
- Python 3.11 or newer is required (3.9 and 3.10 are no longer
  supported); the `fast` extra (`cbitstruct`) was removed
- `pixie16.tasks` moved to `pixie16.pipeline.tasks`, e.g.
  `from pixie16.pipeline.tasks import TakeData`; the `SetDefaults` task
  was removed
- `pixie16.pipeline` is now a package and `Task` and `Pipeline` were
  rewritten, so custom tasks may need to be updated; set defaults in
  `do_init`, since `do_configure` is only called with a non-empty
  configuration
- `Pipeline.stop()` sends STOP to the first task only, and STOP is passed
  down the chain; `Pipeline.quit()` stops tasks that are still running
  (calling their `do_stop`) and quits the tasks in chain order
- `Settings` uses the same values as settings dicts, e.g. times in us
  instead of raw FPGA values; `Settings.get_by_name`/`set_by_name` raise
  a `KeyError` for names that appear more than once (e.g. `rev`)
- `Settings.from_file` on a `.set` file converts in memory and no longer
  writes `.json` files; unknown file types raise `ValueError`
- Library functions no longer call `sys.exit`: `config.load_config`
  raises `config.ConfigError`, and `boot_module`, `init_system`,
  `load_dsp_parameters_from_file`, `save_dsp_parameters_as_json`,
  `control.boot` and `control.init_and_boot` return success as a bool
- `pixie16-scope` takes `--slot <N>` instead of `--module <N>`
- `compute_fast_trigger_validation`: `baseline_stats["baseline_index"]`
  is in FPGA cycles (10 ns)
- `data_rate_from_file` returns `{}` instead of `0` when there are no
  events; data rates are in MiB/s

### Added
- `LiveDataReader.add_error_callback`
- `pixie16-scope`: live traces, energy spectra, filter and coincidence
  views and parameter tuning, with replay of list-mode files without
  hardware; SDK errors are shown in its status bar
- `pixie16-daq`: Qt GUI to run pipelines, with status, CPU and memory of
  every task
- Pipeline: persistent tasks communicating over ZeroMQ, with status
  reports, heartbeats and error propagation; DummyData and TakeData tasks
- Commands `pixie16-convert-settings` (old `.set` files to `.json`),
  `pixie16-change-setting` and `pixie16-live-coincidence`; `--slots`
  option for `pixie16-parameter-scan`
- `pixie16.helper.parse_runtime` for durations like `1m`, `90m`, `1.5h`,
  `1h30m` or `25s`
- SDK errors are printed in red to stderr, and
  `C_library_sdk.add_error_handler`/`remove_error_handler` let
  applications show them; `C_library_sdk.is_mocked()`
- `config.ConfigError` and `list_mode_data_reader.CorruptDataError`
- `data_rate_from_file`, `data_rate_per_channel_from_file` and
  `timestamps_and_sizes_from_files_generator` to scan list-mode files
- Settings: compare derived or raw values; `Settings` keeps the original
  values
- Log files can be redirected with the environment variable
  `PIXIE16_LOG_DIR` or a `logdir` entry in the `Logging` section of the
  config file
- `trigger_indices_fpga` in the result of `compute_fast_trigger_validation`
- Python 3.14 and 3.15 support
- Documentation: pixie16-scope user guide, pages for the new commands,
  and how errors are reported and how to run without hardware
- Tests: command line tools, GUIs (offscreen), pipeline end to end with
  real processes, settings files, list-mode reader (synthetic events,
  corrupt data, benchmarks); tests that need a crate only run with
  `pytest --hardware`

### Changed
- In mock mode, functions with a `call_pixie` argument run with
  `call_pixie=False` instead of doing nothing
- List-mode reader about 4x faster (51k to 217k events/s); it no longer
  needs bitstruct/cbitstruct
- Pipeline: an idle task waits for messages instead of using 100% CPU;
  `None` and empty containers mean "nothing to send"
  (`pipeline.task.has_data`)
- Tasks: DummyData sends recorded data in the format of
  `read_list_mode_fifo` (a list with one array per module) from a file
  installed with the package; ConvertToEvents and GatherData accept lists
  and dicts; TakeData takes one run per start and sends FINISHED after
  the runtime
- `LiveDataReader` stops on corrupt data instead of spinning forever
- Deprecated: the unused `buffer_size` argument of `read_list_mode_data`
  and `read_list_mode_data_as_events`
- The repository moved from Bitbucket to https://github.com/FSIBT/pypixie16;
  CI runs on GitHub Actions (Linux, Windows, macOS), the documentation
  build fails on warnings, and releases are published from `v*` tags
- Switched to ruff for linting and formatting; updated for numpy 2;
  switched from docopt to docopt-ng
- Updated copyright year and author list

### Fixed
- Pipeline: after a task failed once, the pipeline never reached
  FINISHED; quitting skipped `do_stop` of a failed task and dropped data
  still on its way from the previous task
- Mock mode: `change_raw_setting_from_dict` crashed, and which functions
  were mocked depended on the Python version
- A configured XIA library that could not be loaded (e.g. a missing DLL)
  silently switched to mock mode; the error is now shown
- A quoted `logdir` in the config file failed, and a failing init left
  the working directory changed
- pixie16-scope: Defaults and settings files put raw DSP values into
  fields in µs, V and ADC counts (they are now converted as in XIA's
  SDK); the energy filter overlay was empty; files with 16/18-word
  headers were rejected; corrupt live data froze the display while
  memory grew (the run now stops with an error); a failed settings file
  load did not restart the run; the experimental calculated-energy mode
  crashed
- Control: `change_setting_from_dict` wrote module 0's values to the
  other modules for module bit parameters; `take_MCA_spectra` polled the
  wrong modules; `take_list_mode_data` ignored `modules`; writing numpy
  values and TrigConfig/FastTrigBackplaneEna bit lists failed; SDK error
  messages contained NUL padding; output file numbering in
  `run_list_mode`; progress bar of `take_MCA_spectra`
- Mock mode: wrong function names in messages, helpers were mocked, a
  segfault in `read_statistics_from_module`, `from pixie16 import *` failed
- `config.get_sdk`: PATH separator on Linux/macOS and DLL lookup on Windows
- Settings: `Settings.from_file(.set)` returned None; `convert_old_settings`
  appended to existing files, could write settings and stats to the same
  file and failed with numpy 2; `OldSettings.OffsetVoltage` had the
  wrong sign; `Settings.from_dict` modified its input;
  `compare_module_setting` skipped module-level differences and
  one-sided keys
- List-mode reader: corrupt headers hung the reader (now
  `CorruptDataError`); the stream reader could get stuck on partial
  events; empty files; `sort_events_by_channel` ignored `channel_list`;
  better hint when files are given out of order; `read_mca_mode_data`
  failed; `data_rate` functions with a single path or an empty list
- analyze: 1-D input, `calculate_CFD` default thresholds, rounding of
  filter lengths, `filter_range`, baseline window of
  `compute_fast_trigger_validation` (included the pulse and skewed
  energies); plot: `MCA` with `ax` and `pdf`, `CFD` filter units and
  marks
- Pipeline: numpy arrays as data ("truth value of an array is
  ambiguous"); a failed `do_start`/`do_stop` was ignored; `do_stop` ran
  twice on stop; `do_quit` never ran and quitting could hang
- Tasks: DummyData sent garbage and never finished; SortEvents failed
  when not configured; GatherData could not save data and ignored
  `binary_save_path`; TakeData did not work
- pixie16-daq: crashed on start and with durations like `1m`, showed
  every task as active, and did not react when a run finished or failed
- pixie16-scope: Start overwrote all channels with channel 0's settings;
  Apply while stopped started a run; polarity read from the wrong bit;
  thread-safety of live List Mode; shutdown left timers, threads and the
  run active; presets and settings files were not applied; auto-save,
  persistence histogram and memory handling; plots not updated at the
  end of a run; the raw traces axis is in ADC counts, not volts; crashes
  from concurrent calls into the C library
- pixie16-scope: default settings could not be loaded without the
  `importlib_resources` backport
- pixie16-binary-browser: start with matplotlib >= 3.9, single-channel
  files, loading another file, traces of different lengths
- pixie16-coincidence: crashes for large delays, loading settings
- pixie16-parameter-scan and `scan.py` were not functional, and `--help`
  crashed on Windows when piped; pixie16-scope could not select a slot;
  several commands parsed their arguments at import time
- Comparing settings did not print the second value

### Removed
- `tests/files/bin/pixie16-data-01.bin` (a byte-swapped copy of
  `pixie16_binary_data-full.bin`)
- `requirements.txt` (out of date; the dependencies are in `pyproject.toml`)
- Unused dependencies: numba, more_itertools, importlib-resources,
  setuptools and setuptools_scm (only needed to build)

## [3.1.0] 2025-02-15

### Added
- Added config settings to set up multiplicity and coincidences
  easier, e.g. without binary encoding
- Added documentation on how to change settings and take data

## [3.0.0] - 2024-03-23

The main change it a new and improved list mode data reader.

### Changed
- switched from pk_resources to importlib.metadata
- switched from setup.cfg to pyproject.toml
- removed setup.py
- changed source layout to move package into src/ directory
- updated copyright year
- updated minimum requirement to python >= 3.9 and run py-update
  (mostly because of numpy)
- Support pixie16 SDK 4.0.0
- Improved list mode data reader (faster and code refactoring)

### Fixed
- fix loading of default settings
- fix binary-browser: qt5->qt6 transition
- fix binary-browser: loading list mode data
- fix pyproject.toml urls to work better with PyPi
- fix streaming dummy data

## [2.0.0] - 2023-02-18

Mostly small changes, the main reason for the 2.0.0 release is the update to
pyqt6 which can break user interfaces.

### Changed
- Updated Qt widgets to PyQt6
- switch to platformdirs (on mac the user config location changes, so we
  still keep appdirs around and move files to the new location)
- updated versions used by pre-commit
- use rich more to format output

### Added
- Added py.typed marker file for better type hint support
- error check when loading settings files
- new functions that takes list of events and returns a dictionary with lists
  sorted by channel number

### Fixed
- When sorting raw events in a data pipeline, fix handling of event
  timestamps (e.g. set timestamp to the approximately correct time in
  unix-time). Ability to handle data that got taken from several runs,
  e.g. list mode runs that get interrupted by MCA runs where the FPGA
  counter for the time gets reset

## [1.0.0] - 2022-07-26

### Changed
- Renamed 'master' branch to 'main'
- The library does not keep track of the boot or init status anymore
- Swapped out tqdm for rich for better terminal support
- Only load C-library when needed (useful if, e.g., looking at binary
  data on a different computer without the C-library installed)
- `change_setting_from_dict` now calls `write_single_parameter` and therefore
  also does checks and other side effects (e.g. set Peaksample). If you want
  to overwrite these values and avoid checks/side-effects, use `change_raw_setting_from_dict`
- Moved command line scripts into pixie16/cli and use entry points for installation

### Added
- Support for new SDK from XIA (>= 3.3). In the process we made some
  function names more pythonic and clearer and added better
  documentation. One big change is the way settings files are saved
  now (two instead of one and the format changed from binary to json)
- Quick way to run a whole pipline (by calling .execute())

### Removed
- Support for old XIA library (Some low level functions also got removed)

### Fixed
- Building of docs
- Reading of binary data when traces are enabled.

## [0.7] - 2022-01-29
### Added
- Function that empties the FIFO
- pipeline & tasks: add names to some predefined tasks
- binary browser: captures some more errors when calculating fast_triggers

### Changed
- remove unused argument from `start_listmode_run`

### Fixed
- fix type in `ListModeDataReader`
- pipeline & tasks: fix status updates
- building docs (missing mock for cbitstruct)

## [0.6] - 2021-05-25
### Added
- added 1d and 2d parameter scan functionality
- added a Qt-based browser for binary files: pixie16-binary-browser
- added a Qt-based program to test/plot coincidence conditions: pixie16-coincidence
- add python 3.9 to setup.py
- pyproject.toml for black, pylint, and setuptools_scm config
- config.py: path to firmware, etc
- control.py: more high level functions to run data acquisition
- pipeline.py/tasks.py: multiprocess classes to run data acquisition pipeline in parallel
- updated tests, e.g., for code in pixie16/analysis.py and new settings and list-data reader

### Changed
- dropped python 3.6 (since we are using dataclasses, a 3.7 feature)
- replaced datashader with fast-histograms to speed up import
- switched to setuptools_scm
- moved low level C-library interface to their own files
- lots of cleanup across the code base
- replaced read_list_mode_data and reading of settings with new implementation.
  Settings can now be read with units using `pint` which makes transforming of units easier.
- updated documentation

## [0.5] - 2020-04-06
### Added
- added this CHANGELOG.md
- when plotting MCA spectra add option to rebin
- add python 3.8 to setup.py

### Changed
- fixed missing parameters in control.py
- fixed up more doc-strings
- fixed calculations of L for internal filters
- code cleanup (flake8)
- fixed plotting of energy sums
- add missing close statements to matplotib figures
- read_list_mode_data: allow strings for file name instead of only Path objects

