"""The scope's binary replay and live data give the same events as before."""

from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pytest

from pixie16.read import StreamDecoder, decode_files
from pixie16.ui.scope.binary_loader import load_events
from pixie16.ui.scope.hits import Hit, hits_from_table

BIN = Path(__file__).parent / "files" / "bin"
PARQUET = Path(__file__).parent / "files" / "parquet"

# file -> the events the old Event based reader gave for it
OLD_READER = {
    "pixie16_binary_data-full.bin": "full-old-reader.parquet",
    "split-all.bin": "split-all-old-reader.parquet",
}


def check_hits(hits, expected: pd.DataFrame):
    """The hits have the values of the old reader (-1 where missing)."""
    assert len(hits) == len(expected) > 0
    for hit, (_, row) in zip(hits, expected.iterrows()):
        for field in Hit._fields:
            if field == "trace":
                assert np.array_equal(hit.trace, np.asarray(row["trace"]))
                assert hit.trace.dtype == np.uint16
            else:
                assert getattr(hit, field) == row[field], field


@pytest.mark.parametrize("name", OLD_READER)
def test_replay_gives_the_events_of_the_old_reader(name):
    expected = pd.read_parquet(PARQUET / OLD_READER[name])
    # the replay sorts by timestamp (stable)
    expected = expected.sort_values("timestamp", kind="stable")
    check_hits(load_events(BIN / name), expected)


@pytest.mark.parametrize("name", OLD_READER)
def test_live_tables_give_the_events_of_the_old_reader(name):
    """Tables from the StreamDecoder (all groups, in chunks) and slices of them."""
    expected = pd.read_parquet(PARQUET / OLD_READER[name])
    words = np.fromfile(BIN / name, dtype="<u4")
    decoder = StreamDecoder()
    hits = []
    for chunk in np.array_split(words, 7):
        decoder.put(chunk)
        table = decoder.pop()
        # the bridge may get slices of a table, e.g. from the pipeline
        half = table.num_rows // 2
        hits += hits_from_table(table.slice(0, half))
        hits += hits_from_table(table.slice(half))
    check_hits(hits, expected)


def test_hits_of_a_table_with_several_chunks():
    table = decode_files([BIN / "split-all.bin"]).table
    combined = pa.concat_tables([table.slice(0, 4), table.slice(4)])
    assert combined.column("trace").num_chunks == 2
    expected = pd.read_parquet(PARQUET / "split-all-old-reader.parquet")
    check_hits(hits_from_table(combined), expected)


def test_hits_of_an_empty_table():
    table = decode_files([BIN / "split-all.bin"]).table
    assert hits_from_table(table.slice(0, 0)) == []
