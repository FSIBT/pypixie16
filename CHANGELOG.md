# Changelog
All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project tries to adhere to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Breaking changes
- `pixie16-scope` takes `--slot <N>` instead of `--module <N>`
- `config.load_config` raises `config.ConfigError` instead of exiting
- `Settings.get_by_name`/`set_by_name` raise a `KeyError` for names that
  appear more than once (e.g. `rev`) instead of returning one of them
- `compute_fast_trigger_validation`: `baseline_stats["baseline_index"]`
  is now in FPGA cycles (10 ns)
- `data_rate_from_file` returns `{}` instead of `0` when there are no events
- `pixie16.tasks` moved to `pixie16.pipeline.tasks`, so for example use
  `from pixie16.pipeline.tasks import TakeData`
- `pixie16.pipeline` is now a package and `Task` and `Pipeline` were
  refactored, so custom tasks may need to be updated
- The `SetDefaults` task was removed
- Python 3.9 and 3.10 and the `fast` extra (`cbitstruct`) are no longer supported
- `Settings` now uses the same values as settings dicts, e.g., times are
  in us instead of raw FPGA values

### Added
- `pixie16.helper.parse_runtime` to parse durations like `1m`, `90m`,
  `1.5h`, `1h30m` or `25s` (plain numbers are seconds)
- Documentation: user guide for pixie16-scope with screenshots, pages for
  pixie16-convert-settings and pixie16-change-setting; README with CI,
  Python version, license and ruff badges
- `pixie16-convert-settings` command to convert old `.set` files to `.json`
- pixie16-scope: headless tests; hardware integration tests rewritten
  against the real API (`pytest --hardware`, slot from `PIXIE16_TEST_SLOT`)
- SDK errors print in red to stderr; `C_library_sdk.add_error_handler`
  and `remove_error_handler` let applications show them (pixie16-scope
  shows them in the status bar)
- `C_library_sdk.is_mocked()`, `config.ConfigError`,
  `list_mode_data_reader.CorruptDataError`
- `pixie16-change-setting` and `pixie16-live-coincidence` commands (moved
  from the top-level scripts into `pixie16.cli`)
- `--slots` option for `pixie16-parameter-scan`
- `trigger_indices_fpga` in the result of `compute_fast_trigger_validation`
- Tests: CLI smoke tests, `.set` settings files, settings comparison,
  data rates, corrupt list-mode data, analyze, plot, binary browser and
  coincidence GUI; hardware tests only run with `pytest --hardware`
- Python 3.14 and 3.15 support
- CI: tests run on Linux, Windows and macOS, plus a ruff lint check
- new pixie16-scope: live view of data and ability to replay binary data files
- Tests: synthetic event tests, API coverage, and benchmarks for list-mode reader
- Pipeline: persistent tasks with ZMQ-based communication
- Pipeline: comprehensive status reporting with memory usage and CPU tracking
- Pipeline: heartbeat monitoring and error propagation
- Tasks: new DummyData and TakeData tasks for testing
- pixie16-daq: new Qt-based GUI application for data acquisition with
  pipeline management and real-time status monitoring
- Settings class now stores the original values, but uses the
  same values as used when settings values using a dict, e.g., units
  for times are in us, instead of raw FPGA values.
- When comparing settings, you can now compare either the derived
  values or the raw values.
- Ability to redirect logfile to a directory using an environmental
  variable (`PIXIE16_LOG_DIR`) or a "Logging"->"logdir" entry in the
  config file
- Function `data_rate_from_file` to get data rate in MB/s
- Function `timestamps_and_sizes_from_files_generator` for efficient event scanning

### Changed
- Tasks: DummyData sends a list with one array per module (like
  `read_list_mode_fifo`) from a recording installed with the package;
  ConvertToEvents and GatherData accept lists and dicts
- Tasks: TakeData boots on the first start, takes one run per start and
  sends FINISHED after the runtime; stopping ends the run early
- Pipeline: `Pipeline.stop()` sends STOP only to the first task; it is
  passed down the chain, so every task finishes its queue and calls
  `do_stop` once, in order
- Pipeline: `Pipeline.quit()` quits the tasks in chain order (data sent
  by `do_stop` still reaches the later tasks), waits up to `timeout`
  seconds (default 30) per task and then terminates it, and closes its
  socket and ZeroMQ context
- Pipeline: quitting a task that is still running calls its `do_stop`
  (e.g. closing an application during a run now ends the run and saves
  data), and `do_quit` is now actually called
- CI: the documentation build fails on Sphinx warnings
- `boot_module`, `init_system`, `load_dsp_parameters_from_file`,
  `save_dsp_parameters_as_json`, `control.boot` and `init_and_boot`
  return success as a bool instead of exiting or returning None
- `Settings.from_file` on a `.set` file converts in memory and no longer
  writes `.json` files
- Data rates are documented as MiB/s (the values are unchanged)
- `LiveDataReader` stops on corrupt stream data instead of spinning forever
- Deprecated: the unused `buffer_size` argument of `read_list_mode_data`
  and `read_list_mode_data_as_events`
- The repository moved from Bitbucket to https://github.com/FSIBT/pypixie16
- CI now runs on GitHub Actions and releases are published on `v*` tags
- List mode reader performance: 4.25x faster (51K → 217K events/sec)
- Updated copyright year to 2026
- Updated author list in pyproject.toml
- Switched to using ruff instead of pyupgrade and black
- Minimum python required: 3.11 (to stay in sync with numpy and pandas)
- Update for numpy 2.0: numpy.ndarray no longer uses newbyteorder directly
- Better error message if binary files are loaded out of order
- DataAcquisition UI: improved layout and status display
- Pipeline: refactored with better error handling and task lifecycle management
- Tasks: improved queue management and status reporting frequency

### Fixed
- pixie16-daq: crashed on start (missing argument), crashed when starting
  a run with a duration like `1m` and ignored such durations for MCA and
  traces, showed every task as active, and did not reset the UI when a
  run finished or failed (a failed task now stops the run and shows a
  message)
- Tasks: DummyData sent garbage (byte-swapped test file read as bytes),
  needed the source tree and never sent FINISHED; pixie16-daq ran
  PickSingleModule before ConvertToEvents
- Tasks: SortEvents failed when not configured; GatherData could not save
  data (`datetime.today`) and ignored `binary_save_path`
- Pipeline: data checks failed for numpy arrays ("truth value of an array
  is ambiguous") and dropped `0`/`False`; only `None` and empty
  containers mean "nothing to send" (`pipeline.task.has_data`)
- Pipeline: a running task with an empty queue used 100% CPU
- Pipeline: a failing `do_start`/`do_stop` was reported but the task
  continued as if nothing happened; it now stays PANICKING (FINISHED is
  still passed on, so the pipeline still finishes)
- Pipeline: `do_stop` was called twice per task on `Pipeline.stop()`
- pixie16-scope: the raw traces axis said volts but shows ADC counts
- pixie16-scope: plots were not updated with the last events when a run
  or replay ended (a short replay showed nothing), and tabs opened after
  a run ended stayed empty
- `pixie16-parameter-scan --help` and `--list-parameters` crashed on
  Windows (Python < 3.15) when the output was piped (non-ASCII `μs`)
- pixie16-scope: Start overwrote every channel with channel 0's
  trigger, energy and trace settings; Apply while stopped started a
  hardware run; polarity was read from the wrong ChanCSRa bit when
  loading settings; channel 6 was always added to the channel list
- pixie16-scope: live List Mode events updated widgets from the reader
  thread, and replay flooded the Qt event queue
- pixie16-scope: closing the window or Ctrl+C left timers, threads and
  the hardware run active; plot timers ran while idle
- pixie16-scope: Load Preset always failed, and loading settings from a
  file or defaults claimed to apply values that were not written
- pixie16-scope: auto-save kept saving the old plotter after a mode
  switch and never saved MCA data; high memory use silently wiped data
  every second; the persistence histogram smeared counts when its range
  grew and clipped negative traces; unknown modes changed hardware
  settings before being rejected; `update_parameter` did not validate
- `change_setting_from_dict` wrote module 0's values to the second and
  later modules for module bit parameters
- `take_MCA_spectra` polled list positions instead of module numbers;
  `take_list_mode_data` ignored `modules` and mis-reported progress
- Mock mode: wrong function names in messages, helpers and imported
  classes were mocked, a segfault in `read_statistics_from_module`, and
  `from pixie16 import *` failed
- SDK error messages contained NUL padding; writing numpy values and
  TrigConfig/FastTrigBackplaneEna bit lists failed
- `config.get_sdk`: PATH separator on Linux/macOS and DLL lookup on Windows
- Library code no longer calls `sys.exit`
- `scan.py` and `pixie16-parameter-scan` were not functional; only time
  parameters are converted from ns to us
- `pixie16-scope` could not select a slot; several CLIs parsed arguments
  at import time
- `Settings.from_file` on a `.set` file returned None
- `convert_old_settings`: appended to existing json files, could write
  settings and stats to the same file, failed with numpy 2 and `Path`
  arguments
- `OldSettings.OffsetVoltage` had the wrong sign
- `Settings.from_dict` modified its input
- `compare_module_setting` skipped module-level differences and keys
  present on only one side, and failed for settings created with `from_dict`
- `sort_events_by_channel` ignored `channel_list`
- `read_list_mode_data` did not print the out-of-order hint
- `data_rate` functions with a single path or an empty list
- `read_mca_mode_data` failed (missing numpy import)
- Empty files in a list of list-mode files are skipped
- Corrupt event headers raise `CorruptDataError` instead of hanging
- analyze: 1-D input in `get_fast_trigger_index`/`calculate_CFD`,
  `calculate_CFD` default thresholds, rounding of L/G in
  `calculate_filter`, `filter_range` handling, baseline window in
  `compute_fast_trigger_validation` (included the pulse and skewed
  energies), linearity fit without triggers
- plot: `MCA` with `ax` and `pdf`, `CFD` filter units and CFD mark
  pairing, `advindexing_roll` modifying its input
- pixie16-binary-browser: start with matplotlib >= 3.9, single-channel
  files, state when loading another file, stale trigger positions,
  traces of different lengths
- pixie16-coincidence: crashes for large delays, loading settings, and
  loaded settings not used in the plot
- pixie16-scope: crashes from concurrent calls into the C library and
  from filters that do not fit into the trace length
- pixie16-scope: hardware parameters are applied asynchronously and only
  when requested, and acquisition restarts after applying them
- pixie16-scope: trace alignment and energy, fast trigger, SCA and
  coincidence logic displays
- pixie16-scope: replay of binary files, including format validation
- Handling of output file numbering in `run_list_mode`
- Don't remove channels variable when using `change_setting_from_dict`
- ListModeDataReader in combination with Streamreader could get stuck
  when only a partial event was in the buffer that was longer than 4
  words
- Comparing settings did not print second value
- Progress bar display when taking MCA data with `take_MCA_spectra`
- Switch from docopt to docopt-ng

### Removed
- `tests/files/bin/pixie16-data-01.bin`, a byte-swapped copy of
  `pixie16_binary_data-full.bin`
- Dependency on bitstruct and cbitstruct packages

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

