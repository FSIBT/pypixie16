# Getting started

## Installation

Pypixie16 is available on [PyPI](https://pypi.org/project/pypixie16/).
We recommend [uv](https://docs.astral.sh/uv/), which also installs Python
if needed.

To only use the programs, for example `pixie16-scope`:

```console
$ uv tool install pypixie16
$ pixie16-scope --dummy
```

(and later `uv tool upgrade pypixie16`). To use the package in your own
project:

```console
$ uv add pypixie16
```

or, for a single script, without a project:

```console
$ uv run --with pypixie16 my_script.py
```

With pip, use `pip install pypixie16`, and `pip install -U pypixie16` to
update it.

### From the git repository

```console
$ git clone https://github.com/FSIBT/pypixie16.git
$ cd pypixie16
$ uv sync --extra test
$ uv run pytest
```

or, with pip, `pip install -e ".[test]"`. This builds the Rust extension that
reads list-mode data, if a Rust toolchain is installed (see
[rustup](https://rustup.rs)); otherwise pypixie16 uses a slower numpy
version (see [Reading list-mode data](reading-list-mode-data.md)).

To build this documentation (needs Python 3.13 or newer):

```console
$ uv sync --group docs
$ uv run python -m sphinx -W --keep-going -b html docs/source docs/_build/html
```

`docs/make_pictures.py` takes the pictures of the programs again. It uses
simulated data and needs no display.


## Configuration

To read and analyze files, no configuration is needed. To take data and
talk to the Pixie-16, you need to let pypixie16 know where the C-library files are
located. We store this information in a `config.ini` file in the
appropriate directory depending on the operating system. If it doesn't
exist, the module will let you know the path and content for the file.

As an example, the following config file sets all the required variables:
```
[Libraries]
sdk = c:\Users\experiment\pixie16-software\Pixie16Api.dll

[Data]
datadir = c:\Users\experiment\data

[Firmware.default]
ComFPGAConfigFile = c:\Users\experiment\pixie16-software\syspixie16
SPFPGAConfigFile = c:\Users\experiment\pixie16-software\fippixie16
DSPCodeFile = c:\Users\experiment\pixie16-software\Pixie16DSP.ldr
DSPVarFile = c:\Users\experiment\pixie16-software\Pixie16DSP.var
SettingFile = c:\Users\experiment\default-setting-file.json
```

### Versions of XIA's library

pypixie16 works with version 3.3 and later of XIA's
[PixieSDK](https://github.com/xiallc/pixie_sdk). Version 5.3.0 is only
tested with the modules that the library simulates, not yet with a real
one. To use another version, change `sdk` in the config file. Since
version 4.1.0

- settings can only be read, saved, or changed when no run is active, see
  [Errors](pixie16-errors.md), and
- the library cannot load the old binary `.set` files. Convert them with
  `pixie16-convert-settings`.

### Firmware

Apart from the path to the library, the config file includes the
path to the firmware that should be used (several configurations
can be saved by using "Firmware.\<name\>" as an additional header) and the
path to where the data should be stored.

A firmware section can also set `CFDWeight`, the weight w of the CFD
(eq. 3-5 of the manual) that the firmware uses. XIA's firmware of the
500 MHz modules uses w = 1, the default; custom firmware can use
another binary fraction, e.g. `CFDWeight = 0.3125` for w = 5/16. The
weight is not in the data or settings files, so the binary browser and
the scope take it from the `[Firmware.default]` section to calculate the
CFD as the Pixie-16 does.

## First steps

The quickest way to get going is `pixie16-scope` (see
[pixie16-scope](pixie16-scope.md)): it boots the module, shows traces
and spectra, and lets you tune the parameters while you watch. With
`pixie16-scope --dummy` you can also look at recorded list-mode files
without any hardware.

## Using the module

Once installed, import it with

```python
import pixie16
```

[Reading list-mode data](reading-list-mode-data.md) shows how to read
files, and [Taking data](pixie16-run.md) how to control a module.
