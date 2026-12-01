"""Tests for the ctypes wrapper around XIA's SDK (no hardware needed)."""

from pixie16 import C_library_sdk as SDK


def test_all_lists_every_documented_sdk_wrapper():
    for name in SDK.__all__:
        assert callable(getattr(SDK, name)), name

    # the module docstring has a table "SDK name -> python name"
    documented = {
        line.removeprefix("     - ").strip()
        for line in SDK.__doc__.splitlines()
        if line.startswith("     - ")
    } - {"python name"}
    assert "copy_DSP_parameters" in documented
    assert documented <= set(SDK.__all__)
