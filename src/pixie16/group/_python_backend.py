"""Pure-Python backend of the hit grouper.

This backend and the Rust extension (``pixie16._native.group_hits``)
implement the same function, :func:`group_hits`, and must return
identical results for every input. :mod:`pixie16.group` wraps it.

Arguments of ``group_hits``:

``channel`` (uint8), ``timestamp`` (uint64)
    One entry per hit, in the order the hits are grouped.
``allowed``
    Boolean array with 65536 entries, indexed by the channel mask of a
    group (bit ``c`` set if channel ``c`` is in it): True if the group
    is complete.
``members``
    Channel mask of the channels that take part; hits on other channels
    are skipped.
``window``
    A hit that is not in the group yet starts a new group if it is more
    than ``window`` from the group's earliest hit.
``n_carried``
    The first ``n_carried`` hits are the unfinished group of the
    previous call. They start as the current group and are not counted
    again.
``extend_mask``, ``extend_window``, ``extend_reference``
    Once a group is complete, a hit on a channel in ``extend_mask``
    that is not in the group yet joins it if it is at most
    ``extend_window`` from the hit on channel ``extend_reference``
    (from the group's earliest hit if ``extend_reference`` is -1, or
    never if the group has no hit on that channel). ``extend_mask`` 0
    turns this off.

Result (a dict):

``index``
    int64 array of shape (number of groups, 16): the hit (index into the
    input) of each channel of each group, -1 for a channel without a
    hit, in the order the groups are closed.
``closed_at``
    int64 array, one entry per group: the index of the hit that closed
    it, or the number of hits if the end of the input did.
``pending``
    int64 array: the hits of the unfinished group, in arrival order.
``counts``, ``first``
    int64 arrays with one entry per counter in ``COUNTERS``: how often
    it was counted and the index of the hit at which it was counted
    first (the number of hits for the end of the input, -1 if never).
"""

import numpy as np

COUNTERS = (
    ("input", "outside-group"),
    ("verified", "total"),
    ("time-window", "incomplete-group"),
    ("time-window", "discarded-input"),
    ("group", "incomplete-group"),
    ("group", "discarded-input"),
)
OUTSIDE, VERIFIED, TW_GROUPS, TW_HITS, DUP_GROUPS, DUP_HITS = range(6)


def group_hits(
    channel,
    timestamp,
    allowed,
    members,
    window,
    n_carried=0,
    extend_mask=0,
    extend_window=0,
    extend_reference=-1,
):
    channel = np.asarray(channel, dtype=np.uint8)
    timestamp = np.asarray(timestamp, dtype=np.uint64)
    allowed = np.asarray(allowed, dtype=bool)
    if len(channel) != len(timestamp):
        raise ValueError("channel and timestamp must have the same length")
    if len(allowed) != 65536:
        raise ValueError("allowed must have 65536 entries")
    n = len(channel)
    if not 0 <= n_carried <= n:
        raise ValueError("n_carried must be between 0 and the number of hits")
    ch = channel.tolist()
    ts = timestamp.tolist()
    ok = allowed.tolist()

    groups = []
    closed_at = []
    counts = [0] * len(COUNTERS)
    first = [-1] * len(COUNTERS)

    def count(k, i, value=1):
        counts[k] += value
        if first[k] < 0:
            first[k] = i

    cur = []  # hits of the current group
    hit = [-1] * 16  # hit per channel of the current group
    mask = 0
    tmin = 0

    def close(i):
        nonlocal cur, hit, mask
        count(VERIFIED, i)
        groups.append(hit)
        closed_at.append(i)
        cur, hit, mask = [], [-1] * 16, 0

    def drop():
        nonlocal cur, hit, mask
        cur, hit, mask = [], [-1] * 16, 0

    def add(i):
        nonlocal mask, tmin
        if not cur or ts[i] < tmin:
            tmin = ts[i]
        cur.append(i)
        hit[ch[i]] = i
        mask |= 1 << ch[i]

    for i in range(n_carried):
        add(i)

    for i in range(n_carried, n):
        c = ch[i]
        bit = 1 << c
        if not members & bit:
            count(OUTSIDE, i)
            continue
        t = ts[i]
        if ok[mask]:
            if extend_mask & bit and not mask & bit:
                if extend_reference < 0:
                    ref = tmin
                else:
                    ref = (
                        ts[hit[extend_reference]]
                        if hit[extend_reference] >= 0
                        else None
                    )
                if ref is not None and abs(t - ref) <= extend_window:
                    add(i)
                    continue
            close(i)
        if not mask & bit:
            if cur and abs(t - tmin) > window:
                count(TW_GROUPS, i)
                count(TW_HITS, i, len(cur))
                drop()
        else:
            count(DUP_GROUPS, i)
            count(DUP_HITS, i, len(cur))
            drop()
        add(i)
    if ok[mask]:
        close(n)

    return {
        "index": np.array(groups, dtype=np.int64).reshape(len(groups), 16),
        "closed_at": np.array(closed_at, dtype=np.int64),
        "pending": np.array(cur, dtype=np.int64),
        "counts": np.array(counts, dtype=np.int64),
        "first": np.array(first, dtype=np.int64),
    }
