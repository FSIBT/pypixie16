"""Smoke tests for the command line programs."""

import pytest

from pixie16.cli import live_coincidence


def test_live_coincidence_not_available(capsys):
    with pytest.raises(SystemExit) as e:
        live_coincidence.main([])
    assert e.value.code == 1
    assert "not available yet" in capsys.readouterr().err
