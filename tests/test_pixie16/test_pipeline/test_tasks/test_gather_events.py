import unittest.mock as mock

import pyarrow as pa

import pixie16


def table(*values):
    return pa.table({"timestamp": pa.array(values, pa.uint64())})


def test_configuration():
    task = pixie16.pipeline.tasks.GatherEvents()
    task.do_init()
    assert task.size == 1_000_000
    task.do_configure({"size": 5})
    assert task.size == 5
    task.do_configure({})
    assert task.size == 1_000_000


def test_gathers_tables_until_size_rows():
    task = pixie16.pipeline.tasks.GatherEvents()
    task.do_init()
    task.do_configure({"size": 3})
    task.do_start()

    with mock.patch.object(task, "report") as report:
        assert task.do_work(table(1, 2)) is None
        out = task.do_work(table(3, 4))
        report.assert_called_once()
    assert out.equals(table(1, 2, 3, 4))
    assert task.count == 1

    task.do_work(table(5))
    with (
        mock.patch.object(task, "send") as send,
        mock.patch.object(task, "report"),
    ):
        task.do_stop()
    assert send.call_args[0][0].equals(table(5))
    assert task.queue == [] and task.rows == 0
