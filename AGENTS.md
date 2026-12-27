# AGENTS.md

This file provides guidance to AI coding agents when working with code in this repository.

## Project Overview

**pypixie16** is a Python interface for XIA Pixie-16 digitizer hardware, providing:
- Low-level SDK interface via ctypes
- High-level data acquisition and control
- Real-time data visualization (oscilloscope, MCA)
- Multi-process data processing pipelines
- Binary data file readers with high-performance parsing

**Primary use cases:**
- Nuclear physics experiments (gamma-ray spectroscopy, coincidence measurements)
- Real-time data acquisition from Pixie-16 modules
- Post-acquisition binary data analysis
- Parameter optimization and scanning

## Repository Structure

```
pypixie16/
├── src/pixie16/           # Main package source
│   ├── control.py         # Hardware control interface (C library wrapper)
│   ├── analyze.py         # Data analysis utilities
│   ├── config.py          # Configuration file handling
│   ├── plot.py            # Plotting utilities
│   ├── pipeline/          # ZMQ-based multiprocessing framework
│   │   ├── pipeline.py    # Pipeline orchestrator
│   │   ├── task.py        # Base Task class
│   │   └── tasks/         # Specific task implementations
│   ├── read/              # Data readers
│   │   ├── list_mode/     # High-performance binary reader (optimized)
│   │   ├── settings/      # Settings file readers
│   │   └── mca.py         # MCA spectrum reader
│   ├── ui/                # PyQt6 GUI applications
│   │   ├── scope/         # Oscilloscope interface (pixie16-scope)
│   │   ├── DataAcquisition.py  # DAQ control (pixie16-daq)
│   │   └── binary_browser/     # Binary file browser
│   └── cli/               # Command-line tools
├── tests/                 # Test suite with fixtures
├── docs/                  # Sphinx documentation
└── pyproject.toml         # Project metadata and dependencies
```

## Development Setup

### Prerequisites
- Python 3.11+ (supports 3.11, 3.12, 3.13, 3.14, 3.15)
- Scientific stack: NumPy, Pandas, Matplotlib
- PyQt6 for GUI applications
- XIA Pixie-16 SDK (optional, mocked if unavailable)

### Installation
```bash
# Install in development mode
pip install -e .

# Install with test dependencies
pip install -e ".[test]"

# Install the documentation dependencies (a uv dependency group, Python >= 3.13)
uv sync --group docs
```

### CLI Applications
After installation, these commands are available:
- `pixie16-scope` - Real-time oscilloscope and list mode viewer
- `pixie16-daq` - Data acquisition control with pipeline management
- `pixie16-binary-browser` - Binary data file visualization
- `pixie16-coincidence` - Coincidence analysis tool
- `pixie16-parameter-scan` - Parameter optimization

## Code Quality and Style

### Formatting and Linting
**ALWAYS run ruff before committing:**
```bash
# Format code
ruff format .

# Lint and auto-fix
ruff check --fix .
```

### Pre-commit Hooks
The project uses pre-commit hooks for automated checks:
```bash
# Install hooks (one-time setup)
pre-commit install

# Run manually
pre-commit run --all-files
```

**Active hooks:**
- Trailing whitespace removal
- TOML/YAML/JSON validation
- Merge conflict detection
- Python debug statement detection
- ruff formatting
- ruff linting

### Code Style Guidelines
- Line length: 88 characters (ruff default)
- Quote style: double quotes
- Docstring format: Google style with Napoleon extension
- Type hints: encouraged but not required
- Follow existing patterns in the codebase

## Git Workflow

### Commit Philosophy
**Prefer many small, logical commits over large, monolithic ones.**

✅ **Good commit practices:**
- Each commit should represent a single logical change
- Commit message clearly describes what changed and why
- Easy to review, understand, and revert if needed
- Enables granular git history and bisecting

❌ **Avoid:**
- Mixing unrelated changes in one commit
- Committing commented-out code or debug prints
- Giant commits with "various fixes" messages

### File Staging
**NEVER use `git add .` or `git add -A`** - Always specify files explicitly:
```bash
# Good - explicit file staging
git add src/pixie16/read/list_mode/list_mode_data_reader.py
git add tests/test_pixie16/test_read/test_event_parsing.py

# Bad - stages everything indiscriminately
git add .
git add -A
```

This prevents accidentally committing:
- Sensitive files (.env, credentials)
- Binary test data
- IDE configuration files
- Temporary debugging files

### Commit Message Format
Use **conventional commits** (since 5.0.0): `type: what is better now`, in lower case.

**Examples:**
```
fix: the tasks of a pipeline do not repeat the error about the library
feat: the processes of a pipeline have the name of their task
build: skip the 32-bit Windows wheel
ci: let the release wait for the tests on main instead of running them again
docs: update changelog for 5.1.0
```

**Types:** `feat`, `fix`, `docs`, `build` (packaging, wheels, dependencies), `ci`,
`test`, `chore`.

Add a body that explains why, unless the line says it all: what went wrong for the
user, and what changes for them. Older commits use component prefixes (`read:`,
`scope:`, `pipeline:`); do not use them for new commits.

### Files that stay local
`docs/superpowers/` holds design documents and plans of AI assistants. It is in
`.gitignore` and is never committed.

### Line endings
Keep the line endings of a file. A few files have CRLF (e.g. `docs/make.bat`,
`src/pixie16/data/default.json`); rewriting a file with a tool that changes them makes
every line show up in the diff.

### Running Tests
```bash
# Run all tests
pytest

# Run specific test file
pytest tests/test_pixie16/test_read/test_read.py

# Run with coverage
pytest --cov=pixie16 --cov-report=html

# Run benchmarks
pytest tests/test_pixie16/test_read/test_benchmark.py -v
```

## Key Architecture Patterns

### 1. Pipeline Framework (multiprocessing + ZMQ)
The `pipeline` module implements a task-based data processing system:

**Components:**
- `Pipeline`: Router/orchestrator managing task lifecycle
- `Task`: Base class for processing units (runs in separate process)
- `Message`: Communication protocol between components
- `Status`: State management (INIT, CONNECT, START, STOP, etc.)

**Communication:**
- ZeroMQ for inter-process messaging
- DEALER/ROUTER pattern for command/control
- PUSH/PULL for data flow
- Each task runs in a daemon process with watchdog loop

**Typical pipeline:**
```
LoadFiles → GatherData → ConvertToEvents → SortEvents → SaveData
```

### 2. List Mode Data Reader (High Performance)
Located in `src/pixie16/read/list_mode/`, this module parses binary event data from Pixie-16 hardware.

**Columnar decoder** (`columnar.py`): decodes all events into one numpy
array per field, returned as a pyarrow Table or a pandas DataFrame.
Two backends with the same contract, `decode_words(words, clock_ns,
table, check_consistency, max_events) -> dict`:
- `pixie16._native`: Rust extension (`rust/src/lib.rs`, PyO3 + numpy,
  abi3), 1-3 GB/s
- `_python_backend.py`: numpy fallback, ~1 GB/s if all events have the
  same length, ~120 MB/s otherwise

`pixie16.read.BACKEND` says which is used; `PIXIE16_PURE_PYTHON=1`
forces numpy. Both backends must give identical results
(`tests/test_pixie16/test_read/test_backends.py`).

**Key functions:**
- `read_list_mode_data(files)` → pandas DataFrame (compact dtypes,
  nullable columns for groups only some events have, Arrow trace column)
- `decode(words)`, `decode_files(files)` → `DecodeResult`
- `StreamDecoder` → decode data arriving in pieces
- `traces(data, channel=...)` → 2-D numpy array of traces
- `events_from_files_generator`, `ListModeDataReader`, `StreamReader`,
  `FileReader` (`list_mode_data_reader.py`) → old one-`Event`-per-event
  readers, still used by the pipeline and the live reader

### 3. Hardware Control (SDK Wrapper)
`control.py` provides Pythonic interface to XIA's C SDK:

**Features:**
- Automatic SDK loading with fallback to mock mode
- Context managers for boot/init
- High-level functions for data acquisition
- Parameter validation and units handling (via pint)

**Mock mode:** Allows development without hardware by simulating SDK functions

### 4. GUI Applications (PyQt6)
All GUIs use PyQt6 with modular design.

**pixie16-daq:**
- Pipeline control interface
- Real-time status monitoring
- Configuration management
- Run control (MCA, list mode, traces)

### 5. pixie16-scope Architecture (Detailed)

The scope (`src/pixie16/ui/scope/`) is the primary real-time visualization tool. Entry point: `pixie16-scope` CLI → `cli/scope.py` → `PixieScopeApp`.

**File-by-file breakdown:**

| File | Role |
|---|---|
| `app.py` | Main QMainWindow. Owns all components, connects signals, manages acquisition start/stop. Split layout: left=plots, right=controls. |
| `hardware_manager.py` | Wraps the C SDK. Parameter cache (per module/channel), `update_parameter()`, `refresh_parameter_cache()`, `end_run()`. Thread lock for SDK calls. Routes params to `set_channel_parameter`, `set_module_parameter`, or `change_setting_from_dict` depending on type. |
| `parameter_controls.py` | Collapsible right-panel widget with 7 tabs: Trigger, Energy, Timing, Traces, CFD, QDC, Hardware. Each tab has spinboxes for its params. "Apply to Channel" button writes only the active tab's params. Channel/module selector triggers hardware read-back. |
| `parameter_validation.py` | `PixieParameterValidator` with `ParameterSpec` dataclass per param. Range checking, type coercion, constraint warnings. Module-type aware (100MHz vs 250MHz vs 500MHz). |
| `traces_plotter.py` | Central tab container with 4 sub-tabs: Histogram, Raw Traces, Single Channel Analysis, Coincidence Logic. Owns `hardware_params` dict used for filter computations. Manages trace buffers (deque per channel), persistence histograms, polarity, time axis calculation. |
| `spectrum_plotter.py` | `ContinuousSpectrumPlotter` — real-time energy histogram from list mode events. Bins energies, shows per-channel spectra with legend. Auto-scale, log scale, background subtraction. |
| `mca_spectrum_plotter.py` | `MCASpectrumPlotter` — MCA histogram mode display (up to 32k bins). Different from spectrum_plotter (MCA mode vs list mode). |
| `coincidence_logic_tab.py` | Binary logic visualization: 6 steps (Local Fast Trigger → Backplane → Chan Trig → Validation → Processing → Validated Processing). Two display modes: trigger-aligned and reference-channel. |
| `channel_controls.py` | Channel enable/disable checkboxes, display channel selection. |
| `fwhm_analyzer.py` | Peak detection using scipy.signal.find_peaks, Gaussian fitting with lmfit for FWHM calculation. |
| `fwhm_widget.py` | UI for ROI (Region of Interest) selection on spectra, Gaussian peak fitting display, FWHM readout. |
| `binary_loader.py` | Loads `.bin` list mode files for offline replay. Integrates with Start/Stop buttons. |
| `traces_replay.py` | Stores traces in a circular buffer, provides navigation (prev/next/jump) for reviewing captured waveforms. |
| `data_manager.py` | `DataSettingsManager` — manages save directories, file naming, data format settings. |
| `auto_save_buffer.py` | Periodically auto-saves trace buffers, MCA data, and histograms to a cache directory. Handles cleanup of old cache files. |
| `persistence_histogram.py` | `PersistenceHistogram` — fast 2D histogram accumulation using `fast_histogram` library for persistence-mode trace display. |

**Signal/data flow for parameter changes:**
```
ParameterControls.apply_to_channel()
  → emits parameter_changed(name, value, module, channel) per param
  → app.apply_all_parameters() accumulates + debounces (50ms)
  → app._execute_apply_batch():
      1. stop_acquisition() + kill FIFO timer
      2. processEvents() to flush pending callbacks
      3. px.control.end_run() + sleep for DSP settle
      4. pixie_hw.update_parameter() per param (writes to SDK)
      5. pixie_hw.refresh_parameters() (reads back from hardware)
      6. set_all_parameters() on UI (only params that were written)
      7. _sync_parameter_to_plotter() (updates traces_plotter.hardware_params)
      8. start_acquisition() to resume
```

**Signal/data flow for live data:**
```
FIFO timer (50ms) → read_list_mode_fifo()
  → pixie_hw.read_list_mode_data() → list of Events
  → for each event with trace:
      traces_plotter.add_trace_data(channel, trace, energy, timestamp)
      coincidence_tab.add_event_with_trace(event)
  → for each event energy:
      spectrum_plotter.add_energy(channel, energy)
```

**Key internal state in traces_plotter:**
- `hardware_params` dict — filter settings (fast_L, fast_G, fast_threshold, energy_L/G/R/P, decay_ns, CFD params). Global, updated by `_sync_parameter_to_plotter`. Single Channel Analysis reads per-channel from hardware_manager on channel switch.
- `trace_data[channel]` — deque of raw traces per channel (maxlen=1000)
- `trace_delay_ns[channel]` — per-channel trace delay for time axis
- `channel_polarity[channel]` — per-channel polarity inversion
- `display_channels` — which channels are visible on raw traces

**PIXIE SDK constraints:**
- C library is NOT thread-safe — all SDK calls must be serialized on one thread
- Parameters require run to be stopped before writing (end_run → write → start_run)
- Some params (TRIGGER_THRESHOLD) are capped by DSP based on filter settings
- `Pixie16WriteSglChanPar` can segfault on invalid params (e.g., TRIGGER_RISETIME too large for trace length)

## Configuration

Uses `config.ini` in platform-specific directories (via `platformdirs`):

**Typical config.ini:**
```ini
[Libraries]
sdk = /path/to/xia/sdk/lib/libPixie16Api.so

[Data]
datadir = /path/to/data/output

[Firmware.default]
ComFPGAConfigFile = /path/to/firmware/syspixie16
SPFPGAConfigFile = /path/to/firmware/fippixie16
DSPCodeFile = /path/to/firmware/Pixie16DSP.ldr
DSPVarFile = /path/to/firmware/Pixie16DSP.var
SettingFile = /path/to/default-settings.json

[Logging]
logdir = /path/to/logs
```

## Important Files for Agents

### When modifying data reading performance:
- `src/pixie16/read/list_mode/columnar.py` - Columnar decoder (public API)
- `src/pixie16/read/list_mode/_python_backend.py` - numpy backend
- `rust/src/lib.rs` - Rust backend (run `cargo fmt` and `cargo clippy`)
- `src/pixie16/read/list_mode/list_mode_data_reader.py` - Old Event readers
- `tests/test_pixie16/test_read/test_columnar.py` - Decoder tests (both backends)
- `tests/test_pixie16/test_read/test_backends.py` - Backends give identical results
- `tests/test_pixie16/test_read/test_read.py` - Integration tests
- `tests/test_pixie16/test_read/test_benchmark.py` - Performance benchmarks

### When modifying pipeline:
- `src/pixie16/pipeline/pipeline.py` - Pipeline orchestrator
- `src/pixie16/pipeline/task.py` - Base Task class
- `src/pixie16/pipeline/tasks/*.py` - Specific task implementations
- `tests/test_pixie16/test_pipeline/` - Pipeline tests

### When modifying GUIs:
- `src/pixie16/ui/scope/app.py` - Main scope application
- `src/pixie16/ui/DataAcquisition.py` - DAQ interface
- `src/pixie16/cli/*.py` - CLI entry points

## Testing Guidelines

- **Always run full test suite** before major changes: `pytest tests/test_pixie16/test_read/ -v`
- **Add tests for new features** following existing patterns
- **Benchmark performance-critical code** using pytest-benchmark
- **Test with real data files** from `tests/files/bin/`

## Changelog Maintenance

**`CHANGELOG.md`** follows [Keep a Changelog](https://keepachangelog.com/) and Semantic
Versioning. It is updated in its own `docs:` commit (e.g. `docs: update changelog for
5.1.0`), usually before a release, not in the commits of the changes. Categories:
Added, Changed, Fixed, Removed.

## Releases

1. Push the commits to `main`. The push runs the tests.
2. Update `CHANGELOG.md` in its own commit and push it.
3. Tag that commit with an annotated tag `vX.Y.Z` and push the tag. The release workflow
   (`.github/workflows/release.yml`) does not run the tests again: its first job waits
   for the Tests run of the tagged commit on `main`. If that run was cancelled or
   failed, run it again, then run the release again.
- GitHub's macOS arm64 runners are scarce, and macOS jobs are often cancelled ("not
  acquired by Runner"). Run them again later with `gh run rerun <id> --failed`; do not
  change the workflows to work around this. The macOS Intel wheel stays.

## Common Optimization Targets

### Performance-critical areas:
1. **List mode reader** (`read/list_mode/`) - Binary parsing hot path
2. **Pipeline message passing** - ZMQ communication overhead
3. **GUI update frequency** - Real-time plot rendering
4. **Memory usage** - Large dataset handling in pipelines

### When optimizing:
- Profile first (cProfile, line_profiler)
- Measure improvement with benchmarks
- Keep code readable and maintainable
- Document performance characteristics in commit messages
- Add regression tests for performance targets

## Dependencies

**Core scientific stack:**
- numpy, pandas, scipy - Numerical computing
- matplotlib - Plotting
- pyqtgraph - Fast real-time plotting for GUIs

**Data processing:**
- msgspec - Fast serialization for Event objects
- pyarrow - Parquet file I/O
- tables (PyTables) - HDF5 support

**GUI and system:**
- PyQt6 - GUI framework
- pyzmq - ZeroMQ messaging
- psutil - System monitoring

**No longer used (removed):**
- bitstruct, cbitstruct - Replaced with direct bitwise operations

## Support and Documentation

- **Documentation:** https://pypixie16.readthedocs.io/
- **Issues:** https://github.com/FSIBT/pypixie16/issues
- **License:** BSD License
- **Contact:** apersaud@lbl.gov (primary maintainer)
