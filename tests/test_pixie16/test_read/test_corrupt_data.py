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


def test_live_data_reader_stops_on_corrupt_data(capsys):
    """The live reader must not spin forever on a corrupt stream."""
    from pixie16.live.live_data_reader import LiveDataReader

    live = LiveDataReader(initial_buffer_size=100)
    events = []
    live.add_event_callback(events.append)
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
    from pixie16.live.live_data_reader import LiveDataReader

    live = LiveDataReader(initial_buffer_size=100)
    errors = []
    live.add_error_callback(errors.append)
    live.add_data(header_words(0, 4))
    live.start_processing()
    live.processing_thread.join(timeout=5)

    try:
        assert len(errors) == 1
        assert "Corrupt data in stream" in errors[0]
        assert live.error == errors[0]

        buffered = len(live.stream_reader)
        live.add_data(np.zeros(10_000, dtype=np.uint32))
        assert len(live.stream_reader) == buffered
    finally:
        live.stop_processing()
