"""Pure-Python (numpy) backend of the columnar list-mode decoder.

This backend and the Rust extension (``pixie16._native``) implement the
same function, :func:`decode_words`, and must return identical results
for every input, including corrupt input. The shared layer in
``columnar.py`` turns the result into tables and DataFrames.

The decoding happens in two steps:

1. Find the word offset of every event ("walk"). This is the only
   sequential part: each header gives the length of its event, so the
   next header is only known after reading this one. If all events
   have the same length (true for every production file we have), the
   walk is a single vectorized check; otherwise it is a Python loop
   over the event headers.
2. Decode all fields with vectorized numpy gathers.

Result of ``decode_words`` (a dict):

``n``, ``consumed``
    Number of complete events decoded and words used by them.
``error``
    ``None`` or a tuple ``(kind, offset, header_length, event_length,
    expected_header_length, expected_event_length)`` describing the
    first problem found (see ``ERROR_*``). Nothing else is returned in
    this case.
``channel``, ``slot``, ``crate``, ``header_length``
(uint8), ``event_length`` (uint16), ``pileup``, ``trace_flag``,
``CFD_error`` (bool), ``CFD_fraction`` (float64), ``energy`` (uint16),
``timestamp`` (uint64)
    One entry per event.
``has_esum``, ``has_qdc``, ``has_ext``, ``has_trace``
    Boolean arrays, which events have this group. Only present if at
    least one event has the group, in which case the group's value
    columns are present too (``Esum_*``, ``baseline``, ``QDCSum0-7``,
    ``ext_timestamp``, ``trace_values``/``trace_offsets``). Values of
    events without the group are 0.

The consistency ``table`` is a uint32 array with 4096 entries, indexed
by the low 12 bits of the first header word (crate, slot, channel). An
entry holds bits 12-30 of that word (header and event length) of the
first event seen for that channel, 0 if none was seen. It is only
updated if no error occurs.
"""

import numpy as np

ERROR_HEADER_LENGTH = 1  # invalid header length
ERROR_EVENT_LENGTH = 2  # event length shorter than the header length
ERROR_INCONSISTENT = 3  # lengths differ from the first event of the channel

VALID_HEADER_LENGTHS = (4, 6, 8, 10, 12, 14, 16, 18)
_VALID = np.zeros(32, dtype=bool)
_VALID[list(VALID_HEADER_LENGTHS)] = True

# which extra header groups exist, by header length
_HAS_ESUM = np.zeros(32, dtype=bool)
_HAS_QDC = np.zeros(32, dtype=bool)
_HAS_EXT = np.zeros(32, dtype=bool)
for _h in VALID_HEADER_LENGTHS:
    _x = _h - 4
    _HAS_ESUM[_h] = _x in (4, 6, 12, 14)
    _HAS_QDC[_h] = _x in (8, 10, 12, 14)
    _HAS_EXT[_h] = _x in (2, 6, 10, 14)

TABLE_SIZE = 4096


def _make_cfd_table() -> np.ndarray:
    """CFD fraction for the high 16 bits of header word 2.

    ``((bits - 1) + fractional_time / 8192) * 2``, or 0 if bits == 7
    (CFD error). A lookup is faster than computing it, and gives the
    same values: every step is exact in float64.
    """
    value = np.arange(1 << 16)
    bits = value >> 13
    fraction = ((bits - 1) + (value & 0x1FFF) / 8192) * 2
    fraction[bits == 7] = 0.0
    return fraction


_CFD_FRACTION = _make_cfd_table()
_LENGTH_MASK = 0x7FFFF  # header length (5 bits) and event length (14 bits)


def _check_word0(w0: int) -> tuple | None:
    """Return the error tuple for an impossible first header word."""
    event_length = (w0 >> 17) & 0x3FFF
    header_length = (w0 >> 12) & 0x1F
    if not _VALID[header_length]:
        return (ERROR_HEADER_LENGTH, header_length, event_length)
    if event_length < header_length:
        return (ERROR_EVENT_LENGTH, header_length, event_length)
    return None


def _walk_fixed(words: np.ndarray, limit: int | None):
    """Fast path: all events have the same header and event length.

    Returns the event length if the leading events (as many as fit, at
    most ``limit``) all start with a header of the same lengths as the
    first one, otherwise None.
    """
    n = len(words)
    if n == 0:
        return None
    w0 = int(words[0])
    if _check_word0(w0) is not None:
        return None
    length = (w0 >> 17) & 0x3FFF
    count = n // length
    if limit is not None:
        count = min(count, limit)
    if count < 2:
        return None
    heads = words[: count * length : length]
    mask = np.uint32(_LENGTH_MASK << 12)
    if not np.all((heads & mask) == (w0 & mask)):
        return None
    return length, count


def _make_step_table() -> np.ndarray:
    """Event length for bits 12-30 of a first header word, 0 if invalid."""
    bits = np.arange(1 << 19, dtype=np.uint32)
    header_length = bits & 0x1F
    event_length = bits >> 5
    ok = _VALID[header_length] & (event_length >= header_length)
    return np.where(ok, event_length, 0).astype(np.uint16)


_STEP = _make_step_table()


def _walk_loop(words: np.ndarray, start: int, count: int, limit: int | None):
    """Walk the headers one by one, starting at word ``start``.

    ``count`` events were already found before ``start``. Returns
    (offsets, end, error) where error is None or (offset, kind,
    header_length, event_length).
    """
    n = len(words)
    offsets = []
    append = offsets.append
    pos = start
    error = None
    max_new = n if limit is None else limit - count
    # The event length of every word, if it were a header (0 if that
    # header would be invalid), computed with numpy and converted to a
    # list, which is much faster to index than a numpy array. Done in
    # blocks to limit the memory use.
    block = 1 << 18
    while pos < n and len(offsets) < max_new:
        block_start = pos
        block_end = min(pos + block, n)
        steps = _STEP[(words[block_start:block_end] >> 12) & _LENGTH_MASK].tolist()
        while pos < block_end:
            if len(offsets) >= max_new:
                break
            step = steps[pos - block_start]
            if not step:
                kind, h, e = _check_word0(int(words[pos]))
                error = (pos, kind, h, e)
                break
            if pos + step > n:
                break  # incomplete event at the end
            append(pos)
            pos += step
        else:
            continue
        break
    return offsets, pos, error


def _check_consistency(table, key, lengths):
    """Compare each event's lengths with the first event of its channel.

    Returns the updated table and the index of the first event that
    does not match (None if all match). Uses histograms instead of
    sorting, since the check must be cheap for the common case where
    everything matches.
    """
    new_table = table.copy()
    if np.ndim(lengths) == 0:
        values = np.array([lengths])
    else:
        values = np.flatnonzero(np.bincount(lengths))
    present = np.zeros((len(values), TABLE_SIZE), dtype=bool)
    for i, v in enumerate(values):
        sel = key if len(values) == 1 else key[lengths == v]
        present[i] = np.bincount(sel, minlength=TABLE_SIZE) > 0
    conflict = present.sum(axis=0) > 1
    for i, v in enumerate(values):
        conflict |= present[i] & (table != 0) & (table != v)
    if not conflict.any():
        for i, v in enumerate(values):
            new_table[present[i] & (table == 0)] = v
        return new_table, None

    # slow path, only for bad data: replay the events in order
    lengths = np.broadcast_to(lengths, key.shape)
    unseen = table[key] == 0
    keys_unseen, first = np.unique(key[unseen], return_index=True)
    new_table[keys_unseen] = lengths[unseen][first]
    bad = np.flatnonzero(lengths != new_table[key])
    return new_table, int(bad[0])


def _error(kind, offset, h, e, expected_h=0, expected_e=0):
    return {"error": (kind, offset, h, e, expected_h, expected_e)}


def decode_words(
    words: np.ndarray,
    clock_ns: int,
    table: np.ndarray,
    check_consistency: bool = True,
    max_events: int | None = None,
) -> dict:
    """Walk and decode list-mode words into columns (see module docstring)."""
    if max_events is not None and max_events < 0:
        raise ValueError("max_events must not be negative")

    # --- walk
    fixed = _walk_fixed(words, max_events)
    if fixed is not None:
        length, count = fixed
        start = length * count
    else:
        length, count, start = None, 0, 0
    rest, end, walk_error = _walk_loop(words, start, count, max_events)
    if rest and length is not None:
        # the fixed-length part is followed by other events
        offsets = np.concatenate(
            (np.arange(0, start, length, dtype=np.uint64), np.array(rest, np.uint64))
        )
        length = None
    else:
        offsets = np.array(rest, dtype=np.uint64)
    n = count if length is not None else len(offsets)

    if length is not None:
        # a strided view, nothing is copied
        header = words[: n * length].reshape(n, length)[:, :4]
    elif n:
        header = words[offsets[:, None] + np.arange(4, dtype=np.uint64)]
    else:
        header = np.zeros((0, 4), dtype=np.uint32)
    w0 = header[:, 0]
    half = header.view(np.uint16)  # (n, 8): low and high half of each word
    byte = header.view(np.uint8)  # (n, 16)

    key = half[:, 0] & np.uint16(0xFFF)
    if length is not None:
        lengths = (int(w0[0]) >> 12) & _LENGTH_MASK
    else:
        lengths = (w0 >> 12) & _LENGTH_MASK

    # --- consistency check: compare every event with the first one of its
    # channel (from earlier chunks or from this one)
    new_table = None
    if check_consistency and n:
        new_table, bad = _check_consistency(table, key, lengths)
        if bad is not None:
            # all walked events come before a header error
            got = int(np.broadcast_to(lengths, key.shape)[bad])
            exp = int(new_table[key[bad]])
            return _error(
                ERROR_INCONSISTENT,
                bad * length if length is not None else int(offsets[bad]),
                got & 0x1F,
                got >> 5,
                exp & 0x1F,
                exp >> 5,
            )
    if walk_error is not None:
        offset, kind, h, e = walk_error
        return _error(kind, offset, h, e)
    if new_table is not None:
        table[:] = new_table

    # --- decode
    out = {"n": n, "consumed": end, "error": None}
    out["channel"] = byte[:, 0] & np.uint8(0xF)
    out["slot"] = byte[:, 0] >> np.uint8(4)
    out["crate"] = byte[:, 1] & np.uint8(0xF)
    if length is not None:
        header_length = np.full(n, (int(w0[0]) >> 12) & 0x1F, dtype=np.uint8)
        event_length = np.full(n, length, dtype=np.uint16)
    else:
        header_length = ((w0 >> 12) & 0x1F).astype(np.uint8)
        event_length = (half[:, 1] >> np.uint16(1)) & np.uint16(0x3FFF)
    out["header_length"] = header_length
    out["event_length"] = event_length
    out["pileup"] = byte[:, 3] >= 0x80

    # words 1 and 2 as one (unaligned) uint64: EVTTIME_LO and EVTTIME_HI are
    # its low 48 bits
    timestamp = byte[:, 4:12].view(np.uint64)[:, 0] & np.uint64(0xFFFF_FFFF_FFFF)
    if clock_ns != 1:
        timestamp *= np.uint64(clock_ns)
    out["timestamp"] = timestamp
    cfd = half[:, 5]  # CFD trigger source bits (3) and fractional time (13)
    out["CFD_error"] = cfd >= 7 << 13
    out["CFD_fraction"] = _CFD_FRACTION[cfd]

    out["energy"] = half[:, 6].copy()
    out["trace_flag"] = byte[:, 15] >= 0x80

    if n == 0:
        return out

    if length is not None:
        h = int(header_length[0])
        has_esum = np.full(n, _HAS_ESUM[h])
        has_qdc = np.full(n, _HAS_QDC[h])
        has_ext = np.full(n, _HAS_EXT[h])
    else:
        has_esum = _HAS_ESUM[header_length]
        has_qdc = _HAS_QDC[header_length]
        has_ext = _HAS_EXT[header_length]

    def extra(has, position, k, dtype=np.uint32):
        """Word ``position + k`` of the events that have the group."""
        values = np.zeros(n, dtype=np.uint32)
        if length is not None:
            # fast path: every event has the group at the same position
            k += int(position[0])
            values[:] = words[k : n * length : length]
        else:
            idx = np.flatnonzero(has)
            values[idx] = words[offsets[idx] + position[idx] + np.uint64(k)]
        return values.view(dtype) if dtype != np.uint32 else values

    if has_esum[0] if length is not None else has_esum.any():
        position = np.full(n, 4, dtype=np.uint64)
        out["has_esum"] = has_esum
        out["Esum_trailing"] = extra(has_esum, position, 0)
        out["Esum_leading"] = extra(has_esum, position, 1)
        out["Esum_gap"] = extra(has_esum, position, 2)
        out["baseline"] = extra(has_esum, position, 3, np.float32)
    if has_qdc[0] if length is not None else has_qdc.any():
        position = 4 + 4 * has_esum.astype(np.uint64)
        out["has_qdc"] = has_qdc
        for i in range(8):
            out[f"QDCSum{i}"] = extra(has_qdc, position, i)
    if has_ext[0] if length is not None else has_ext.any():
        position = 4 + 4 * has_esum.astype(np.uint64) + 8 * has_qdc.astype(np.uint64)
        lo = extra(has_ext, position, 0).astype(np.uint64)
        hi = (extra(has_ext, position, 1) & 0xFFFF).astype(np.uint64)
        out["has_ext"] = has_ext
        out["ext_timestamp"] = lo | (hi << np.uint64(32))

    # --- traces: (event length - header length) words per event
    if length is not None:
        trace_words = np.full(n, length - int(header_length[0]), dtype=np.int64)
    else:
        trace_words = event_length.astype(np.int64) - header_length
    has_trace = trace_words > 0
    if has_trace[0] if length is not None else has_trace.any():
        trace_offsets = np.zeros(n + 1, dtype=np.int64)
        np.cumsum(2 * trace_words, out=trace_offsets[1:])
        if length is not None:
            h = int(header_length[0])
            rows = words[: n * length].reshape(n, length)
            values = np.ascontiguousarray(rows[:, h:]).view(np.uint16).reshape(-1)
        else:
            total = int(trace_words.sum())
            starts = offsets.astype(np.int64) + header_length
            before = np.zeros(n, dtype=np.int64)
            np.cumsum(trace_words[:-1], out=before[1:])
            idx = np.repeat(starts - before, trace_words) + np.arange(
                total, dtype=np.int64
            )
            values = words[idx].astype(np.uint32, copy=False).view(np.uint16)
        out["has_trace"] = has_trace
        out["trace_values"] = values
        out["trace_offsets"] = trace_offsets

    return out
