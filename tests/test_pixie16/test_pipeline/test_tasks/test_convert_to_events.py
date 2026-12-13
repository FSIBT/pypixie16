import numpy as np

import pixie16
from pixie16.read.list_mode.list_mode_data_reader import (
    events_from_files_generator,
)

FILE = "tests/files/bin/pixie16_binary_data-00.bin"


def convert(chunks):
    task = pixie16.pipeline.tasks.ConvertToEvents()
    task.do_init()
    events = {}
    for chunk in chunks:
        for module, ev in task.do_work(chunk).items():
            events.setdefault(module, []).extend(ev)
    return events


def test_list_and_dict_input_split_into_chunks():
    data = np.fromfile(FILE, dtype="<u4")
    expected = [
        (e.channel, e.timestamp) for e in list(events_from_files_generator([FILE]))
    ]
    pieces = np.array_split(data, 7)  # splits events between chunks

    from_list = convert([[p] for p in pieces])
    from_dict = convert([{0: p} for p in pieces])

    for events in (from_list, from_dict):
        assert [(e.channel, e.timestamp) for e in events[0]] == expected
