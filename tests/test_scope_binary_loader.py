"""The scope's binary replay reads the same events as before."""

from pathlib import Path

import numpy as np

from pixie16.read.list_mode.list_mode_data_reader import events_from_files_generator
from pixie16.ui.scope.binary_loader import load_events

BIN = Path(__file__).parent / "files" / "bin"


def old_events(filename):
    events = list(events_from_files_generator([filename]))
    events.sort(key=lambda e: e.timestamp)
    return events


def test_same_events_as_old_reader():
    for name in ["pixie16_binary_data-full.bin", "split-all.bin"]:
        new = load_events(BIN / name)
        old = old_events(BIN / name)
        assert len(new) == len(old) > 0
        for a, b in zip(new, old):
            for field in a.__struct_fields__:
                x, y = getattr(a, field), getattr(b, field)
                if field == "trace":
                    assert np.array_equal(np.asarray(x), np.asarray(y))
                else:
                    assert x == y, field
