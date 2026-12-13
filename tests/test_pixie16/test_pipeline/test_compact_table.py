"""Sliced tables are sent without the buffers of the table they were cut from."""

import pickle
from unittest import mock

import numpy as np
import pyarrow as pa

from pixie16.pipeline import Task
from pixie16.pipeline.task import compact_table


def big_table(n=100_000):
    rng = np.random.default_rng(1)
    lengths = rng.integers(0, 20, n)
    traces = pa.LargeListArray.from_arrays(
        np.concatenate([[0], np.cumsum(lengths)]).astype(np.int64),
        pa.array(rng.integers(0, 2**16, lengths.sum()), type=pa.uint16()),
    )
    return pa.table(
        {
            "channel": pa.array(rng.integers(0, 16, n), type=pa.uint8()),
            "timestamp": pa.array(np.arange(n) * 10, type=pa.uint64()),
            "trace": traces,
        }
    )


def test_a_slice_is_pickled_with_its_own_rows_only():
    table = big_table()
    piece = table.slice(40_000, 1_000)
    compact = compact_table(piece)
    assert compact.equals(piece)
    assert compact.schema == piece.schema
    assert len(pickle.dumps(piece)) > 50 * len(pickle.dumps(compact))
    assert pickle.loads(pickle.dumps(compact)).equals(piece)


def test_a_table_cut_from_several_chunks_keeps_its_rows():
    table = pa.concat_tables([big_table(1000), big_table(1000)])
    piece = table.slice(900, 200)  # spans both chunks
    assert compact_table(piece).equals(piece)


def test_a_whole_table_is_not_copied():
    table = big_table(1000)
    assert compact_table(table) is table
    assert compact_table(table.slice(0, 900)).equals(table.slice(0, 900))


class Sender(Task):
    def do_work(self, datum):
        pass


def test_send_data_sends_a_compact_table():
    task = Sender()
    task._is_final = False
    task._push = mock.Mock()
    piece = big_table().slice(10, 100)
    task.send_data(piece)
    sent = task._push.call_args.args[0].args[0]
    assert sent.equals(piece)
    assert sent.get_total_buffer_size() < 2 * piece.nbytes
