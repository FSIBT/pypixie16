import sys
import time
from unittest import mock

import numpy as np

import pixie16

# pixie16.pipeline.tasks.DummyData is the class; get the module itself
dummy_data_module = sys.modules["pixie16.pipeline.tasks.DummyData"]
from pixie16.read.list_mode.list_mode_data_reader import (
    ListModeDataReader,
    StreamReader,
)


def make_task(**config):
    task = pixie16.pipeline.tasks.DummyData()
    task.do_init()
    if config:
        task.do_configure(config)
    task.do_start()
    return task


def test_defaults():
    task = make_task()
    assert task.modules == [2]
    assert task.runtime == 2
    assert task.chunk_size == 20_000
    assert task.data.dtype == np.dtype("<u4")


def test_sends_one_uint32_array_per_module():
    task = make_task(modules=[2, 3], chunk_size=100)
    with mock.patch.object(dummy_data_module, "PAUSE", 0):
        data = task.do_work(None)
    assert isinstance(data, list) and len(data) == 2
    assert all(d.dtype == np.dtype("<u4") and d.size == 100 for d in data)


def test_chunks_decode_to_the_recorded_events():
    """Chunks split events, like the FIFO; they decode to the same events."""
    task = make_task(chunk_size=1000)
    reader = ListModeDataReader(StreamReader())
    with mock.patch.object(dummy_data_module, "PAUSE", 0):
        for _ in range(-(-task.data.size // 1000)):  # one pass through the file
            reader.reader.put(task.do_work(None)[0])
    events = reader.pop_all()
    assert len(events) == 24598
    assert {e.channel for e in events} == {9, 10}
    assert {e.slot for e in events} == {2}


def test_sends_finished_after_runtime():
    task = make_task(runtime=1)
    task.time_start = time.time() - 2
    with mock.patch.object(task, "send_finished") as finished:
        assert task.do_work(None) is None
    finished.assert_called_once()
