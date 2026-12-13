"""Per-event records for the scope.

The list-mode reader gives tables of events (pyarrow.Table). The scope
handles events one at a time (histograms, traces), so each table is
turned into ``Hit`` records once, when it arrives.
"""

from typing import NamedTuple

import numpy as np
import pyarrow as pa

_EMPTY_TRACE = np.zeros(0, dtype=np.uint16)


class Hit(NamedTuple):
    """One list-mode event, with the fields the scope uses.

    Values an event does not have are -1; ``trace`` is an empty array if
    the event has no trace.
    """

    channel: int
    crate: int
    slot: int
    timestamp: int
    energy: int
    CFD_fraction: float
    Esum_trailing: int
    Esum_leading: int
    Esum_gap: int
    baseline: float
    trace: np.ndarray


_SCALARS = [name for name in Hit._fields if name != "trace"]


def _values(table: pa.Table, name: str) -> list:
    """A column as a list, -1 for missing values (or a missing column)."""
    if name not in table.column_names:
        return [-1] * table.num_rows
    column = table.column(name)
    if column.null_count:
        return [-1 if x is None else x for x in column.to_pylist()]
    return column.to_numpy().tolist()


def _traces(table: pa.Table) -> list:
    if "trace" not in table.column_names:
        return [_EMPTY_TRACE] * table.num_rows
    traces = table.column("trace").combine_chunks()
    # offsets and values of a sliced array still refer to the whole buffer
    offsets = traces.offsets.to_numpy()
    values = traces.values.to_numpy(zero_copy_only=False)
    valid = traces.is_valid().to_numpy(zero_copy_only=False)
    return [
        values[offsets[i] : offsets[i + 1]] if valid[i] else _EMPTY_TRACE
        for i in range(len(traces))
    ]


def hits_from_table(table: pa.Table) -> list[Hit]:
    """The rows of a table of events as Hit records."""
    columns = [_values(table, name) for name in _SCALARS]
    columns.append(_traces(table))
    return [Hit._make(row) for row in zip(*columns)]
