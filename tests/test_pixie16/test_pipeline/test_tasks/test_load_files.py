import importlib
from pathlib import Path
from unittest import mock

import numpy as np
import pyarrow as pa
import pytest

import pixie16

load_files_module = importlib.import_module("pixie16.pipeline.tasks.LoadFiles")

BIN = Path("tests/files/bin")
FILES = [BIN / f"pixie16_binary_data-0{i}.bin" for i in range(5)]
SPLIT = [BIN / "split-01.bin", BIN / "split-02.bin"]


def run(files, batch_size=1000, read_words=None):
    task = pixie16.pipeline.tasks.LoadFiles()
    task.do_init()
    task.do_configure({"files": files, "batch_size": batch_size})
    task.do_start()
    task.report = mock.Mock()
    task.print = mock.Mock()
    task.send_finished = mock.Mock()
    tables = []
    read_words = read_words or load_files_module.READ_WORDS
    with mock.patch.object(load_files_module, "READ_WORDS", read_words):
        while not task.send_finished.called:
            out = task.do_work(None)
            if out is not None:
                tables.append(out)
    return task, tables


def expected(files):
    words = np.concatenate([np.fromfile(f, dtype="<u4") for f in files])
    return pixie16.read.decode(words, all_groups=True).table


@pytest.mark.parametrize("files", [FILES, SPLIT], ids=["5 files", "split event"])
@pytest.mark.parametrize("read_words", [None, 777])
def test_same_events_as_decoding_everything(files, read_words):
    task, tables = run(files, batch_size=1000, read_words=read_words)
    assert all(len(t) <= 1000 for t in tables)
    assert pa.concat_tables(tables).equals(expected(files))
    task.send_finished.assert_called_once()
    task.print.assert_not_called()
    # nothing more after the end
    assert task.do_work(None) is None
    task.send_finished.assert_called_once()


def test_batch_size():
    _, tables = run([BIN / "pixie16_binary_data-full.bin"], batch_size=5000)
    assert [len(t) for t in tables] == [5000] * 4 + [4598]


def test_partial_event_at_the_end_is_reported(tmp_path):
    data = np.fromfile(FILES[0], dtype="<u4")
    partial = tmp_path / "partial.bin"
    data[:-1].tofile(partial)
    with open(partial, "ab") as f:
        f.write(b"\x01\x02")
    task, tables = run([partial])
    # the file already ends with 2 words of an incomplete event
    assert len(pa.concat_tables(tables)) == len(expected([FILES[0]])) == 437
    message = task.print.call_args[0][0]
    assert "bytes at the end of the data" in message


def test_broken_file_in_the_middle(tmp_path):
    broken = tmp_path / "broken.bin"
    broken.write_bytes(FILES[0].read_bytes()[:-2])
    with pytest.raises(pixie16.read.CorruptDataError):
        run([broken, FILES[1]])


def test_needs_files():
    task = pixie16.pipeline.tasks.LoadFiles()
    task.do_init()
    with pytest.raises(ValueError):
        task.do_start()
