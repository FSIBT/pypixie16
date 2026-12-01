"""Tests for the data-rate helpers in the list-mode reader."""

import numpy as np
import pytest

from pixie16.read.list_mode.list_mode_data_reader import (
    data_rate_from_file,
    data_rate_per_channel_from_file,
)

MIB = 1024 * 1024


@pytest.fixture
def rate_file(tmp_path, make_event_words):
    """Three 4-word events: ch 0 and ch 1 in second 0, ch 0 in second 2."""
    words = np.concatenate(
        [
            make_event_words(channel=0, slot=2, crate=0, energy=1, timestamp_ns=10),
            make_event_words(
                channel=1, slot=2, crate=0, energy=1, timestamp_ns=500_000_000
            ),
            make_event_words(
                channel=0, slot=2, crate=0, energy=1, timestamp_ns=2_000_000_000
            ),
        ]
    )
    filename = tmp_path / "data.bin"
    words.tofile(filename)
    return filename


@pytest.mark.parametrize("as_str", [False, True])
def test_data_rate_from_file(rate_file, as_str):
    files = str(rate_file) if as_str else rate_file
    rate = data_rate_from_file(files)
    assert rate == {0: 2 * 16 / MIB, 2: 16 / MIB}


@pytest.mark.parametrize("as_str", [False, True])
def test_data_rate_per_channel_from_file(rate_file, as_str):
    files = str(rate_file) if as_str else rate_file
    rate = data_rate_per_channel_from_file(files)
    assert rate == {0: {0: 16 / MIB, 2: 16 / MIB}, 1: {0: 16 / MIB}}


def test_data_rate_list_of_files(rate_file):
    assert data_rate_from_file([rate_file]) == data_rate_from_file(rate_file)


@pytest.mark.parametrize("func", [data_rate_from_file, data_rate_per_channel_from_file])
def test_data_rate_no_files(func):
    assert func([]) == {}
