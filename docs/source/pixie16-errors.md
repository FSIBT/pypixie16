# Errors and running without hardware

## Errors from XIA's library

Most functions in `pixie16.control` and `pixie16.C_library_sdk` call
XIA's library. If such a call fails, pypixie16

- prints the error message from XIA's library in red to stderr,
- writes it to the log,
- passes it to every handler registered with
  `pixie16.C_library_sdk.add_error_handler`, and
- returns `False` (functions that report success return a bool).

No exception is raised, so a single failed call (e.g. reading one
parameter) does not stop a data acquisition. Applications can show the
messages themselves; `pixie16-scope`, for example, shows them in its
status bar:

```python
from pixie16 import C_library_sdk

def show_error(message: str) -> None:
    print("pixie16 error:", message)

C_library_sdk.add_error_handler(show_error)
...
C_library_sdk.remove_error_handler(show_error)
```

Handlers can be called from any thread. In a Qt application, use a
signal to pass the message on to the GUI thread.

## Booting: `BootError`

Booting is the exception to this rule: if it fails, nothing else can
work. `pixie16.control.init_and_boot` (and `control.boot`) raise
`BootError` (also available as `pixie16.control.BootError`) if

- a firmware file listed in `config.ini` does not exist, or
- XIA's library cannot boot the modules, e.g. because the crate is
  switched off or a module is not in the given slot.

The error is also reported like other errors from XIA's library (see
above). To handle it:

```python
from pixie16 import control

try:
    control.init_and_boot(modules=[2])
except control.BootError as err:
    print(f"Booting failed: {err}")
    # e.g. ask the user to check the crate, retry, or continue without
    # hardware
```

Where pypixie16 catches it already:

- `pixie16-scope` shows the error and offers to continue in dummy mode.
- `pixie16-parameter-scan` and `pixie16-change-setting` print the error
  and exit with exit code 1.
- In a [pipeline](pixie16-run.md), an exception in a task (e.g. in
  `do_init` of a task that boots the modules) puts the task into the
  PANICKING state and is passed to `Pipeline.handle_error`, which prints
  it; applications can override `handle_error`, e.g. to show a dialog.

```{note}
Versions before 4.0 exited the program if a firmware file was missing
and only logged errors from XIA's library during booting.
```

## Configuration: `ConfigError`

If a section or a key that is needed is missing from `config.ini` (see
[Getting started](getting_started.md)), `pixie16.config.load_config`
and the functions that use it, e.g. `init_and_boot`, raise
`pixie16.config.ConfigError`. The message names the missing entries.

## Corrupt list-mode data: `CorruptDataError`

The list-mode readers raise `pixie16.read.CorruptDataError` if an
event header contains impossible values, e.g. because the file is
damaged or files were given in the wrong order. It is a subclass of
`KeyError` and `ValueError`.

## Settings during a run

`pixie16.control.read_settings` raises `pixie16.control.SettingsError` if
XIA's library cannot save the settings. The most common reason is an
active run: since version 4.1.0 of the PixieSDK, settings can only be
read, saved, or changed before a run is started or after
`pixie16.control.end_run`. Reading the data, spectra, and statistics
works during a run.

## Running without hardware (mock mode)

If no XIA library is configured in `config.ini`, or the configured one
cannot be loaded, pypixie16 runs in mock mode. This is the case on most
laptops, in the tests and in CI. If a configured library cannot be
loaded (e.g. because a DLL it needs is missing), the reason is printed
before switching to mock mode.

In mock mode

- `pixie16.C_library_sdk.is_mocked()` returns `True`,
- functions in `pixie16.control` that need the hardware only print a
  `MOCK: ...` message and do nothing (so booting does not raise
  `BootError`),
- functions with a `call_pixie` argument (e.g.
  `change_setting_from_dict`) run with `call_pixie=False`, i.e. they
  compute and return the settings without writing them, and
- reading and analyzing data files works as usual.

To try out the programs without hardware, use `pixie16-scope --dummy`
to replay a recorded list-mode file, or the `DummyData` task in a
pipeline (`pixie16-daq`).
