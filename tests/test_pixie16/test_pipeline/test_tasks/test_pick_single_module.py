import pixie16


def test_pick_single_module():
    task = pixie16.pipeline.tasks.PickSingleModule()
    task.do_init()
    assert task.module == 2

    task.do_configure({"module": 1})
    assert task.module == 1

    events = {0: ["a", "b"], 1: ["c"], 2: ["d"]}
    assert task.do_work(events) == ["c"]
    # nothing for this module: [] is not sent on
    assert task.do_work({0: ["a"]}) == []
