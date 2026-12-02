"""Tests for running pixie16 without XIA's SDK (mock mode)."""

from pathlib import Path
from unittest import mock

import pytest

import pixie16
from pixie16 import control

pytestmark = pytest.mark.skipif(
    not isinstance(control.end_run, mock.Mock),
    reason="XIA SDK library is installed, mock mode not active",
)


def test_star_import():
    namespace = {}
    exec("from pixie16 import *", namespace)
    for name in pixie16.__all__:
        assert name in namespace


def test_mock_prints_its_own_name(capsys):
    control.end_run()
    control.start_histogram_run()
    out = capsys.readouterr().out.splitlines()
    assert out == [
        "MOCK: pixie16.control: function end_run was called",
        "MOCK: pixie16.control: function start_histogram_run was called",
    ]


@pytest.mark.parametrize(
    "name",
    [
        "change_setting_from_dict",
        "change_raw_setting_from_dict",
        "set_defaults_for_module",
        "_change_bit_parameter",
        "_handle_coincidences",
        "_set_bits",
        "read_dummy_settings",
        "read_settings_from_json",
    ],
)
def test_helpers_not_mocked(name):
    assert not isinstance(getattr(control, name), mock.Mock)


def test_imported_names_not_mocked():
    assert control.Path is Path
    assert control.Settings is pixie16.read.Settings
    assert control.Stats is pixie16.read.Stats
    assert control.CrateSettings is pixie16.read.CrateSettings
    assert control.OrderedDict is not None
    assert not isinstance(control.print, mock.Mock)
    assert not isinstance(control.Progress, mock.Mock)


def test_call_pixie_false_works_without_sdk():
    out = control.set_defaults_for_module(0, call_pixie=False)
    assert len(out) > 0

    settings = control.read_dummy_settings([0])
    assert len(settings) > 0


@pytest.mark.parametrize(
    "call",
    [
        lambda: control.change_raw_setting_from_dict(
            {"channels": [(0, 1)], "PeakSample": 5}, call_pixie=True
        ),
        lambda: control.change_raw_setting_from_dict(
            {"channels": [(0, 1)], "PeakSample": 5}
        ),
        lambda: control.change_setting_from_dict(
            {"channels": [(0, 1)], "TRIGGER_THRESHOLD": 100}
        ),
        lambda: control.set_defaults_for_module(0),
    ],
)
def test_call_pixie_functions_run_without_the_pixie(call, capsys):
    """In mock mode, call_pixie=True (also as default) becomes False."""
    call()
    assert "runs with call_pixie=False" in capsys.readouterr().out


@pytest.mark.parametrize(
    "name", ["get_stats", "read_histograms", "save_stats_to_json", "read_settings"]
)
def test_functions_using_sdk_in_comprehensions_are_mocked(name):
    """Names in comprehensions are not in co_names before Python 3.12."""
    assert isinstance(getattr(control, name), mock.Mock)
