"""LiveDataReader decodes data in its worker thread and passes on tables."""

import time
from pathlib import Path

import numpy as np
import pyarrow as pa

from pixie16.live.live_data_reader import LiveDataReader
from pixie16.read import decode_files

BIN = Path(__file__).parent.parent / "files" / "bin"


def wait_for(condition, timeout=10):
    end = time.time() + timeout
    while time.time() < end:
        if condition():
            return True
        time.sleep(0.01)
    return False


def test_tables_have_all_events_in_order():
    filename = BIN / "pixie16_binary_data-full.bin"
    words = np.fromfile(filename, dtype="<u4")
    expected = decode_files([filename]).table

    live = LiveDataReader()
    tables = []
    live.add_table_callback(tables.append)
    live.start_processing()
    try:
        # chunks that split events, added while the worker decodes
        for chunk in np.array_split(words, 50):
            live.add_data(chunk)
        assert wait_for(lambda: sum(t.num_rows for t in tables) == len(expected))
    finally:
        live.stop_processing()

    assert all(t.num_rows for t in tables)
    table = pa.concat_tables(tables)
    for name in expected.column_names:
        assert table.column(name).equals(expected.column(name)), name
    stats = live.get_statistics()
    assert stats["buffer_size"] == 0
    assert stats["bytes_processed"] == 4 * len(words)
    assert live.error is None


def test_incomplete_event_is_held_back():
    words = np.fromfile(BIN / "split-all.bin", dtype="<u4")
    live = LiveDataReader()
    tables = []
    live.add_table_callback(tables.append)
    live.add_data(words[:-3])
    live.start_processing()
    try:
        assert wait_for(lambda: sum(t.num_rows for t in tables) == 8)
        assert live.get_statistics()["buffer_size"] > 0
        live.add_data(words[-3:])
        assert wait_for(lambda: sum(t.num_rows for t in tables) == 9)
        assert live.get_statistics()["buffer_size"] == 0
    finally:
        live.stop_processing()


def test_error_in_a_callback_does_not_stop_processing(capsys):
    words = np.fromfile(BIN / "split-all.bin", dtype="<u4")
    live = LiveDataReader()
    tables = []

    def broken(table):
        raise RuntimeError("oops")

    live.add_table_callback(broken)
    live.add_table_callback(tables.append)
    live.start_processing()
    try:
        live.add_data(words)
        assert wait_for(lambda: tables)
        assert live.is_running and live.error is None
    finally:
        live.stop_processing()
    assert "Error in table callback: oops" in capsys.readouterr().out
