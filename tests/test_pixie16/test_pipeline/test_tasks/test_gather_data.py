from pathlib import Path
from unittest import mock

import numpy as np

import pixie16


def make_task(**config):
    task = pixie16.pipeline.tasks.GatherData()
    task.do_init()
    task.config |= config  # as Task.configure does
    task.do_configure(config)
    task.send_report = mock.Mock()
    task.send_data = mock.Mock()
    task._is_final = False
    return task


def test_save_path_from_config(tmp_path):
    task = make_task(binary_save_path=tmp_path)
    assert task.path == Path(tmp_path)
    # a configuration without a path keeps the current one
    task.do_configure({"binary_size": 10})
    assert task.path == Path(tmp_path)


def test_save_data_writes_files(tmp_path):
    task = make_task(binary_save_path=tmp_path)
    task.save_data({0: np.arange(3, dtype=np.uint32)})
    files = list(tmp_path.glob("data-mod0-*-00000.bin"))
    assert len(files) == 1
    assert np.fromfile(files[0], dtype=np.uint32).tolist() == [0, 1, 2]


def test_list_and_dict_input_and_stop(tmp_path):
    task = make_task(binary_save_path=tmp_path, binary_size=1e9)
    task.do_work([np.arange(2, dtype=np.uint32), np.arange(3, dtype=np.uint32)])
    task.do_work({0: np.arange(2, 4, dtype=np.uint32)})

    task.do_stop()

    sent = task.send_data.call_args[0][0]
    assert sent[0].tolist() == [0, 1, 2, 3]
    assert sent[1].tolist() == [0, 1, 2]
    assert len(list(tmp_path.glob("*.bin"))) == 2


def test_sizes_trigger_send_and_save(tmp_path):
    # 4 bytes per word: send after more than 12 bytes, save after more than 20
    task = make_task(binary_save_path=tmp_path, binary_size=12, binary_save_size=20)
    words = np.arange(2, dtype=np.uint32)  # 8 bytes

    assert task.do_work([words, words[:1]]) is None
    assert task.get_size(task.data_queue) == 8
    out = task.do_work([words, words[:1]])  # module 0 has 16 bytes
    assert out[0].tolist() == [0, 1, 0, 1]
    assert out[1].tolist() == [0, 0]
    assert task.get_size(task.data_queue) == 0
    assert task.get_size(task.data_disk) == 16
    assert not list(tmp_path.glob("*.bin"))

    task.do_work({0: words})  # 24 bytes waiting to be saved
    assert len(list(tmp_path.glob("*.bin"))) == 2
    assert task.get_size(task.data_disk) == 0
    assert task.get_size({0: [words, words]}) == 16
