# PyPixie16

[![Tests](https://github.com/FSIBT/pypixie16/actions/workflows/tests.yml/badge.svg)](https://github.com/FSIBT/pypixie16/actions/workflows/tests.yml)
[![Docs](https://readthedocs.org/projects/pypixie16/badge/?version=latest&style=plastic)](https://pypixie16.readthedocs.io/en/latest/)
[![PyPI version](https://img.shields.io/pypi/v/pypixie16)](https://pypi.org/project/pypixie16/)
[![Python versions](https://img.shields.io/pypi/pyversions/pypixie16)](https://pypi.org/project/pypixie16/)
[![License: BSD](https://img.shields.io/badge/license-BSD-blue)](https://github.com/FSIBT/pypixie16/blob/main/LICENSE.txt)
[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)
[![pre-commit](https://img.shields.io/badge/pre--commit-enabled-brightgreen?logo=pre-commit&logoColor=white)](https://github.com/pre-commit/pre-commit)

Control, read, and analyze data from [XIA](https://www.xia.com/)'s
Pixie-16 digital pulse processors with Python.

pypixie16 provides a ctypes interface to XIA's C library, higher-level
functions to change settings and take data, fast readers for list-mode
and settings files, analysis helpers, and Qt programs to look at the
data.

## pixie16-scope

The easiest way to get started is `pixie16-scope`, a live oscilloscope
and spectrum viewer. It boots a module and shows traces, energy
spectra, the trigger and energy filters, and the coincidence logic as
the data comes in. You can tune the channel parameters while you watch
their effect, and replay recorded list-mode files without any hardware
(`pixie16-scope --dummy`).

![pixie16-scope showing raw traces](https://raw.githubusercontent.com/FSIBT/pypixie16/main/docs/source/images/scope-raw-traces.png)

See the [pixie16-scope documentation](https://pypixie16.readthedocs.io/en/latest/pixie16-scope.html)
for more.

## Installation

With [uv](https://docs.astral.sh/uv/), try the scope without installing
anything:

```
uvx --from pypixie16 pixie16-scope --dummy
```

or add pypixie16 to your project with `uv add pypixie16` (or
`pip install pypixie16`).

To control a module, you also need XIA's Pixie-16 SDK and firmware.
pypixie16 finds them through a `config.ini` file; if it doesn't exist,
the program tells you where to create it and what it should contain.
Without the SDK, pypixie16 runs in mock mode, which is enough to read
and analyze data files.

## Programs

- `pixie16-scope`: live traces, spectra and parameter tuning
- `pixie16-daq`: a window for your own data acquisition pipeline
- `pixie16-binary-browser`: browse list-mode data files
- `pixie16-parameter-scan`: scan one or two parameters and compare MCA spectra
- `pixie16-coincidence`: visualize coincidence settings
- `pixie16-convert-settings`: convert old `.set` settings files to `.json`
- `pixie16-change-setting`: read or change single DSP settings

## Documentation

The documentation is hosted on [Read the Docs](https://pypixie16.readthedocs.io/).

## Known issues

We use revision F of the 500 MHz Pixie-16, and the code has only been
tested with this module. It can probably be adapted for other modules
easily, or might even work as is, but there is no guarantee.

We also always use certain settings for some parameters, and these
might influence some of the analysis code (e.g. FastFilterRange).

## Development

```
git clone https://github.com/FSIBT/pypixie16.git
cd pypixie16
pip install -e ".[test]"
python -m pytest
```

Tests that need a Pixie-16 crate are skipped unless you run
`python -m pytest --hardware`. We use [ruff](https://docs.astral.sh/ruff/)
for linting and formatting; run `pip install pre-commit` and
`pre-commit install` to check every commit. See the
[contributing guide](https://pypixie16.readthedocs.io/en/latest/contributing.html)
for more. Pull requests are welcome.

## License and copyright

See [LICENSE.txt](LICENSE.txt) and [COPYRIGHT.txt](COPYRIGHT.txt).

## Other libraries to control the Pixie-16 (non-Python)

- Experimental Low Energy Nuclear Science Group at the University of
  Tennessee: https://github.com/pixie16
- Fork of the above: https://github.com/spaulaus/paass-lc
- Peking University: https://github.com/pkuNucExp/PKUXIADAQ
