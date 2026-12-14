# Getting started

## Installation

Pypixie16 is available on [PyPi](https://pypi.org/project/pypixie16/)
and can therefore easily be installed using pip.

```
pip install pypixie16
```

or updated

```
pip install -U pypixie16
```


Alternatively you can also install clone the git repository using
```
git clone https://github.com/FSIBT/pypixie16.git
```

You can then install the module in developer mode using
```
pip install -e .
```
from within the git repository. This builds the Rust extension that
reads list-mode data, if a Rust toolchain is installed (see
[rustup](https://rustup.rs)); otherwise pypixie16 uses a slower numpy
version (see [Reading list-mode data](reading-list-mode-data.md)).

If you want to run tests or build the docs locally, you need to add
these as extras during the pip install:
```
pip install -e ".[test,docs]"
```


## Configuration

To use it the module for data acquisition and talking to the Pixie16,
you need to let pypixie16 know where the C-library files are
located. We store this information in a `config.ini` file in the
appropiate directory depending on the operating system. If it doesn't
exist, the module will let you know the path and content for the file.

As an example, the following config file sets all the required variables:
```
[Libraries]
sdk = c:\Users\experiment\pixie16-software\PixieAppDll.dll

[Data]
datadir = c:\Users\experiment\data

[Firmware.default]
ComFPGAConfigFile = c:\Users\experiment\pixie16-software\syspixie16
SPFPGAConfigFile = c:\Users\experiment\pixie16-software\fippixie16
DSPCodeFile = c:\Users\experiment\pixie16-software\Pixie16DSP.ldr
DSPVarFile = c:\Users\experiment\pixie16-software\Pixie16DSP.var
SettingFile = c:\Users\experiment\default-setting-file.json
```

Apart from the path to the library, the config file also includes the
path to the firmware that should be used (here multiple configuration
can be saved by using "Firmware.\<name\>" as additional header and the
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

Once installed, the modules can be imported using
```
import pixie16
```
