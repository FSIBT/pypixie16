"""Corrupt event headers must raise CorruptDataError instead of hanging."""

import numpy as np
import pytest

from pixie16.read.list_mode.list_mode_data_reader import (
    CorruptDataError,
    FileReader,
    ListModeDataReader,
    StreamReader,
    read_list_mode_data,
    timestamps_and_sizes_from_files_generator,
)


def header_words(event_length, header_length, padding=16):
    """Four header words with the given lengths, followed by zero padding."""
    w0 = ((event_length & 0x3FFF) << 17) | ((header_length & 0x1F) << 12)
    words = np.zeros(4 + padding, dtype=np.uint32)
    words[0] = w0
    return words


CORRUPT = [
    pytest.param(0, 4, id="event_length_0"),
    pytest.param(2, 4, id="event_shorter_than_header"),
    pytest.param(4, 2, id="header_length_2"),
    pytest.param(0, 0, id="all_zero"),
    pytest.param(5, 5, id="odd_header_length"),
    pytest.param(20, 20, id="header_length_too_large"),
]


@pytest.mark.parametrize("event_length, header_length", CORRUPT)
def test_stream_reader_pop_all_raises(event_length, header_length):
    sr = StreamReader(initial_buffer_size=100)
    sr.put(header_words(event_length, header_length))
    reader = ListModeDataReader(sr)
    with pytest.raises(CorruptDataError):
        reader.pop_all()


@pytest.mark.parametrize("event_length, header_length", CORRUPT)
def test_file_reader_pop_raises(tmp_path, event_length, header_length):
    filename = tmp_path / "corrupt.bin"
    header_words(event_length, header_length).tofile(filename)
    with FileReader([filename]) as r:
        with pytest.raises(CorruptDataError):
            ListModeDataReader(r).pop()


@pytest.mark.parametrize("event_length, header_length", CORRUPT)
def test_generator_raises(tmp_path, event_length, header_length):
    filename = tmp_path / "corrupt.bin"
    header_words(event_length, header_length).tofile(filename)
    with pytest.raises(CorruptDataError):
        list(timestamps_and_sizes_from_files_generator([filename]))


def test_corrupt_event_after_valid_event(tmp_path, make_event_words):
    good = make_event_words(channel=3, slot=2, crate=0, energy=10, timestamp_ns=10)
    sr = StreamReader(initial_buffer_size=100)
    sr.put(np.concatenate([good, header_words(0, 4)]))
    reader = ListModeDataReader(sr)
    assert reader.pop().channel == 3
    with pytest.raises(CorruptDataError):
        reader.pop()


def test_corrupt_data_error_is_key_and_value_error(tmp_path, capsys):
    """read_list_mode_data keeps raising a KeyError (with the hint)."""
    filename = tmp_path / "corrupt.bin"
    header_words(0, 4).tofile(filename)
    with pytest.raises(KeyError) as excinfo:
        read_list_mode_data(filename)
    assert isinstance(excinfo.value, ValueError)
    assert "not in the same order" in capsys.readouterr().out
    # readable message, not the repr() that KeyError would show
    assert str(excinfo.value).startswith("Corrupt event header")
