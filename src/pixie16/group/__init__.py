"""Group hits into coincidences.

A :class:`Grouper` goes through time-sorted hits (rows of a table with
``channel`` and ``timestamp`` columns, as returned by
:func:`pixie16.read.decode`) and collects hits on different channels that
are close in time into groups. Which sets of channels make a complete
group is up to the caller (see :func:`allowed_from`); the grouper only
returns which rows belong to each group.

The rules, for each hit in order:

1. Hits on channels that are not in ``channels`` are skipped.
2. If the current group is complete, it is closed (and returned). With
   ``extend``, a hit that may extend the group joins it instead, see
   :class:`Extend`.
3. If the hit's channel is already in the current group, the group is
   dropped ("group" statistics). If the hit is more than ``time_window``
   from the earliest hit of the current group, the group is dropped
   ("time-window" statistics).
4. The hit is added to the current group.

At the end of each table, a complete group is closed. An unfinished one
is kept and continued with the next table.

The work is done by the Rust extension ``pixie16._native`` or, if that is
not available, by a pure-Python backend; :data:`BACKEND` says which. Set
the environment variable ``PIXIE16_PURE_PYTHON=1`` to force the Python
backend.
"""

from dataclasses import dataclass
import math
import os
from typing import NamedTuple
from collections.abc import Callable, Iterable

import numpy as np
import pyarrow as pa

from . import _python_backend

__all__ = ["BACKEND", "Extend", "GroupResult", "Grouper", "allowed_from"]


def _load_backend():
    if os.environ.get("PIXIE16_PURE_PYTHON", "") not in ("", "0"):
        return "python", _python_backend.group_hits
    try:
        from pixie16 import _native
    except ImportError:
        return "python", _python_backend.group_hits
    return "rust", _native.group_hits


BACKEND, _group_hits = _load_backend()
"""Which backend groups the hits: ``"rust"`` or ``"python"``."""

N_CHANNELS = 16


def _mask(channels: Iterable[int]) -> int:
    mask = 0
    for c in channels:
        c = int(c)
        if not 0 <= c < N_CHANNELS:
            raise ValueError(f"channel {c} is not between 0 and {N_CHANNELS - 1}")
        mask |= 1 << c
    return mask


def allowed_from(
    is_complete: Callable[[frozenset], bool], channels: Iterable[int]
) -> np.ndarray:
    """Table of complete groups, for :class:`Grouper`.

    Calls ``is_complete`` with every subset of ``channels`` (as a frozenset
    of channel numbers, the empty set included) and returns a boolean
    array with 65536 entries, indexed by the channel mask of a group (bit
    ``c`` set if channel ``c`` is in it).
    """
    channels = sorted(set(int(c) for c in channels))
    _mask(channels)  # check the channel numbers
    allowed = np.zeros(1 << N_CHANNELS, dtype=bool)
    for subset in range(1 << len(channels)):
        members = frozenset(c for k, c in enumerate(channels) if subset >> k & 1)
        allowed[_mask(members)] = bool(is_complete(members))
    return allowed


class Extend(NamedTuple):
    """Let a complete group take more hits before it is closed.

    Once a group is complete, a hit on one of ``channels`` that is not in
    the group yet joins it, if it is at most ``window`` (ns) from the hit
    on channel ``reference``, or from the earliest hit of the group if
    ``reference`` is None. If the group has no hit on ``reference``, it
    is closed as usual.
    """

    channels: Iterable[int]
    window: float
    reference: int | None = None


@dataclass
class GroupResult:
    """Result of :meth:`Grouper.add`.

    ``rows``
        The rows grouped: the unfinished group carried over from the
        previous table, followed by the new table.
    ``index``
        int64 array of shape (number of groups, 16): the row in ``rows``
        of each channel of each group, -1 if the group has no hit on that
        channel. Groups are in the order they were closed; within a
        group, rows increase in the order the hits arrived.
    ``closed_at``
        int64 array, the row of ``rows`` whose hit closed each group, or
        ``len(rows)`` if the end of the table did.
    ``stats``
        Counters of this table, ``{section: {name: count}}``, in the order
        they first occurred: ``input`` (``total``, ``event-<channel>``,
        ``outside-group``), ``verified`` (``total``: groups closed),
        ``time-window`` and ``group`` (``incomplete-group``: groups
        dropped, ``discarded-input``: hits in them). The carried rows are
        not counted again.
    ``n_carried``
        Number of rows carried over from the previous table.
    ``counters``
        The same counters as a list of ``(row, rank, section, name,
        count)``, sorted by where they first occurred: ``row`` is the
        row of ``rows`` whose hit was counted first (``len(rows)`` for
        groups closed by the end of the table), and ``rank`` orders the
        counters of the same hit, in the order the rules above count
        them. Use it to merge counters of your own (for example, errors
        found in the closed groups, at ``closed_at``) in the right place.
    """

    rows: pa.Table
    index: np.ndarray
    closed_at: np.ndarray
    stats: dict
    n_carried: int
    counters: list

    def __len__(self) -> int:
        return len(self.index)


# order of counters that occur at the same hit, and their names
_RANK_TOTAL, _RANK_EVENT = 0, 1
_COUNTER_RANK = 2  # the backend's counters follow, in COUNTERS order


class Grouper:
    """Group hits into coincidences, table by table.

    Parameters
    ----------
    channels
        The channels that take part. Hits on other channels are skipped.
    allowed
        Which groups are complete: the array returned by
        :func:`allowed_from`, or a function that it is called with.
    time_window
        In ns. A hit that is further than this from the earliest hit of
        the current group starts a new group.
    extend
        Optional, see :class:`Extend`.
    """

    def __init__(
        self,
        channels: Iterable[int],
        allowed: np.ndarray | Callable[[frozenset], bool],
        time_window: float,
        extend: Extend | None = None,
    ):
        self.channels = sorted(set(int(c) for c in channels))
        self._members = _mask(self.channels)
        if callable(allowed):
            allowed = allowed_from(allowed, self.channels)
        allowed = np.ascontiguousarray(allowed, dtype=bool)
        if allowed.shape != (1 << N_CHANNELS,):
            raise ValueError("allowed must have 65536 entries")
        self.allowed = allowed
        self.time_window = time_window
        self.extend = extend
        self._pending = None

    @property
    def pending(self) -> int:
        """Number of hits in the unfinished group."""
        return 0 if self._pending is None else len(self._pending)

    @property
    def pending_rows(self) -> pa.Table | None:
        """The rows of the unfinished group, None if there is none."""
        return self._pending

    def reset(self) -> None:
        """Drop the unfinished group."""
        self._pending = None

    def _extend_arguments(self):
        if self.extend is None:
            return 0, 0, -1
        reference = self.extend.reference
        if reference is None:
            reference = -1
        elif not 0 <= int(reference) < N_CHANNELS:
            raise ValueError(f"reference channel {reference} is not a channel")
        return (
            _mask(self.extend.channels),
            math.floor(self.extend.window),
            int(reference),
        )

    def add(self, table: pa.Table) -> GroupResult:
        """Group the rows of ``table`` (after the unfinished group)."""
        rows = table
        n_carried = 0
        if self._pending is not None and len(self._pending):
            n_carried = len(self._pending)
            if self._pending.schema.equals(table.schema):
                rows = pa.concat_tables([self._pending, table])
            else:
                rows = pa.concat_tables(
                    [self._pending, table], promote_options="permissive"
                )
        channel = _column(rows, "channel", np.uint8)
        timestamp = _column(rows, "timestamp", np.uint64)
        extend_mask, extend_window, extend_reference = self._extend_arguments()
        out = _group_hits(
            channel,
            timestamp,
            self.allowed,
            self._members,
            math.floor(self.time_window),
            n_carried,
            extend_mask,
            extend_window,
            extend_reference,
        )
        pending = out["pending"]
        self._pending = rows.take(pending) if len(pending) else None
        counters = _counters(channel, n_carried, out["counts"], out["first"])
        stats = {}
        for _, _, section, name, value in counters:
            stats.setdefault(section, {})[name] = value
        return GroupResult(
            rows, out["index"], out["closed_at"], stats, n_carried, counters
        )


def _column(table: pa.Table, name: str, dtype) -> np.ndarray:
    values = table.column(name).to_numpy()
    return np.ascontiguousarray(values, dtype=dtype)


def _counters(channel, n_carried, counts, first) -> list:
    """All counters, in the order they occurred."""
    entries = []
    new = channel[n_carried:]
    if len(new):
        entries.append((n_carried, _RANK_TOTAL, "input", "total", len(new)))
        values, where, number = np.unique(new, return_index=True, return_counts=True)
        for c, i, k in zip(values.tolist(), where.tolist(), number.tolist()):
            entries.append((n_carried + i, _RANK_EVENT, "input", f"event-{c}", k))
    for k, (section, name) in enumerate(_python_backend.COUNTERS):
        if first[k] >= 0:
            entries.append(
                (int(first[k]), _COUNTER_RANK + k, section, name, int(counts[k]))
            )
    entries.sort(key=lambda e: e[:2])
    return entries
