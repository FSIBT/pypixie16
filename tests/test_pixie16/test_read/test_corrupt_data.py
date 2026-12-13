"""Corrupt event headers must raise CorruptDataError instead of hanging."""

import numpy as np
import pytest

from pixie16.live.live_data_reader import LiveDataReader
from pixie16.read import (
    CorruptDataError,
    StreamDecoder,
    decode_files,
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
def test_stream_decoder_pop_raises(event_length, header_length):
    decoder = StreamDecoder()
    decoder.put(header_words(event_length, header_length))
    with pytest.raises(CorruptDataError):
        decoder.pop()


@pytest.mark.parametrize("event_length, header_length", CORRUPT)
def test_decode_files_raises(tmp_path, event_length, header_length):
    filename = tmp_path / "corrupt.bin"
    header_words(event_length, header_length).tofile(filename)
    with pytest.raises(CorruptDataError):
        decode_files([filename])


@pytest.mark.parametrize("event_length, header_length", CORRUPT)
def test_generator_raises(tmp_path, event_length, header_length):
    filename = tmp_path / "corrupt.bin"
    header_words(event_length, header_length).tofile(filename)
    with pytest.raises(CorruptDataError):
        list(timestamps_and_sizes_from_files_generator([filename]))


def test_corrupt_event_after_valid_event(tmp_path, make_event_words):
    good = make_event_words(channel=3, slot=2, crate=0, energy=10, timestamp_ns=10)
    decoder = StreamDecoder()
    decoder.put(good)
    assert decoder.pop().column("channel").to_pylist() == [3]
    decoder.put(header_words(0, 4))
    with pytest.raises(CorruptDataError) as excinfo:
        decoder.pop()
    # the offset counts from the start of the stream
    assert excinfo.value.offset == len(good)


def test_corrupt_data_error_is_key_and_value_error(tmp_path):
    """read_list_mode_data keeps raising a KeyError, with the hint in it."""
    filename = tmp_path / "corrupt.bin"
    header_words(0, 4).tofile(filename)
    with pytest.raises(KeyError) as excinfo:
        read_list_mode_data(filename)
    assert isinstance(excinfo.value, ValueError)
    assert "not in the same order" in str(excinfo.value)
    assert excinfo.value.offset == 0
    # readable message, not the repr() that KeyError would show
    assert str(excinfo.value).startswith("Corrupt event header")


def test_live_data_reader_stops_on_corrupt_data(capsys):
    """The live reader must not spin forever on a corrupt stream."""
    live = LiveDataReader()
    events = []
    live.add_table_callback(events.append)
    live.add_data(header_words(0, 4))
    live.start_processing()
    live.processing_thread.join(timeout=5)

    try:
        assert not live.processing_thread.is_alive()
        assert not live.is_running
        assert events == []
        assert "Corrupt data in stream" in capsys.readouterr().out
    finally:
        live.stop_processing()


def test_live_data_reader_reports_corrupt_data_and_drops_new_data():
    """After corrupt data the reader reports it and stops buffering data."""
    live = LiveDataReader()
    errors = []
    live.add_error_callback(errors.append)
    live.add_data(header_words(0, 4))
    live.start_processing()
    live.processing_thread.join(timeout=5)

    try:
        assert len(errors) == 1
        assert "Corrupt data in stream" in errors[0]
        assert live.error == errors[0]

        buffered = live.decoder.leftover
        live.add_data(np.zeros(10_000, dtype=np.uint32))
        assert live.decoder.leftover == buffered
    finally:
        live.stop_processing()
