from unittest import mock

import pixie16
from pixie16.read.list_mode.list_mode_data_reader import (
    events_from_files_generator,
)

FILE = "tests/files/bin/pixie16_binary_data-00.bin"


def test_works_without_configuration():
    task = pixie16.pipeline.tasks.SortEvents()
    task.do_init()
    task._is_final = False
    task.send = mock.Mock()
    task.sort_size = 100
    task.N_to_sort = 80

    events = list(events_from_files_generator([FILE]))
    task.do_work(events)
    task.do_stop()

    sent = [e for call in task.send.call_args_list for e in call[0][0]]
    assert len(sent) == len(events)
    times = [e.chunk_timestamp for e in sent[:80]]
    assert times == sorted(times)
