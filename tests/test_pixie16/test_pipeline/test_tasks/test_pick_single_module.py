import pixie16


def test_pick_single_module():
    task = pixie16.pipeline.tasks.PickSingleModule()
    task.do_init()
    assert task.module == 2

    task.do_configure({"module": 1})
    assert task.module == 1

    tables = {0: "table 0", 1: "table 1", 2: "table 2"}
    assert task.do_work(tables) == "table 1"
    # nothing for this module: None is not sent on
    assert task.do_work({0: "table 0"}) is None
