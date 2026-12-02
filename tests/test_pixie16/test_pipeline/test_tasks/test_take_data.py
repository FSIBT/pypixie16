"""TakeData with the pixie16 control functions replaced by fakes."""

import sys
import time
from unittest import mock

import numpy as np
import pytest

import pixie16

# pixie16.pipeline.tasks.TakeData is the class; get the module itself
take_data_module = sys.modules["pixie16.pipeline.tasks.TakeData"]


@pytest.fixture
def control():
    fake = mock.MagicMock()
    fake.init_and_boot.return_value = True
    fake.read_list_mode_fifo.return_value = [np.arange(4, dtype=np.uint32)]
    with mock.patch.object(take_data_module, "control", fake):
        yield fake


def make_task(**config):
    task = pixie16.pipeline.tasks.TakeData()
    task.do_init()
    if config:
        task.do_configure(config)
    task.send_data = mock.Mock()
    task.send_finished = mock.Mock()
    return task


def test_start_boots_once_and_starts_a_run(control):
    task = make_task(modules=[2, 3])
    task.do_start()
    control.init_and_boot.assert_called_once_with(
        modules=[2, 3], verbose=False, boot_pattern=take_data_module.BOOT_PATTERN
    )
    control.start_list_mode_run.assert_called_once()
    assert task.running

    task.do_stop()
    task.do_start()  # same modules: no second boot
    control.init_and_boot.assert_called_once()
    assert control.start_list_mode_run.call_count == 2


def test_boot_failure_raises(control):
    control.init_and_boot.return_value = False
    task = make_task()
    with pytest.raises(RuntimeError, match="Booting"):
        task.do_start()
    control.start_list_mode_run.assert_not_called()


def test_work_reads_the_fifo_while_running(control):
    task = make_task(runtime=100)
    task.do_start()
    data = task.do_work(None)
    assert data == control.read_list_mode_fifo.return_value
    control.read_list_mode_fifo.assert_called_with(
        threshold=take_data_module.THRESHOLD, modules=[2]
    )
    control.end_run.assert_not_called()


def test_run_ends_after_runtime_with_leftover_data(control):
    task = make_task(runtime=1)
    task.do_start()
    task.start_time = time.time() - 2

    assert task.do_work(None) is None

    control.end_run.assert_called_once()
    control.read_list_mode_fifo.assert_called_with(check=False, modules=[2])
    task.send_data.assert_called_once_with(control.read_list_mode_fifo.return_value)
    task.send_finished.assert_called_once()
    assert not task.running


def test_stop_ends_the_run_once(control):
    task = make_task()
    task.do_start()
    task.do_stop()
    task.do_stop()
    control.end_run.assert_called_once()
    task.send_finished.assert_not_called()
