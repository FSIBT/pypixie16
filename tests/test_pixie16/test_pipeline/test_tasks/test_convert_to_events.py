import numpy as np
import pyarrow as pa

import pixie16

FILE = "tests/files/bin/pixie16_binary_data-00.bin"


def convert(chunks):
    task = pixie16.pipeline.tasks.ConvertToEvents()
    task.do_init()
    tables = {}
    for chunk in chunks:
        for module, table in task.do_work(chunk).items():
            tables.setdefault(module, []).append(table)
    return {module: pa.concat_tables(t) for module, t in tables.items()}


def test_list_and_dict_input_split_into_chunks():
    data = np.fromfile(FILE, dtype="<u4")
    expected = pixie16.read.decode(
        np.fromfile(FILE, dtype="<u4"), all_groups=True
    ).table
    pieces = np.array_split(data, 7)  # splits events between chunks

    from_list = convert([[p] for p in pieces])
    from_dict = convert([{0: p} for p in pieces])

    for tables in (from_list, from_dict):
        assert list(tables) == [0]
        assert tables[0].equals(expected)


def test_modules_are_decoded_separately():
    data = np.fromfile(FILE, dtype="<u4")
    expected = pixie16.read.decode(data, all_groups=True).table
    half = len(data) // 2 + 3
    task = pixie16.pipeline.tasks.ConvertToEvents()
    task.do_init()

    first = task.do_work({2: data[:half], 5: data[:2]})
    second = task.do_work({2: data[half:], 5: data[2:]})

    assert set(first) == {2}  # no complete event of module 5 yet
    assert set(second) == {2, 5}
    assert pa.concat_tables([first[2], second[2]]).equals(expected)
    assert second[5].equals(expected)


def test_no_complete_event_gives_an_empty_dict():
    task = pixie16.pipeline.tasks.ConvertToEvents()
    task.do_init()
    data = np.fromfile(FILE, dtype="<u4")
    assert task.do_work([data[:2]]) == {}
    assert task.do_work([None]) == {}
