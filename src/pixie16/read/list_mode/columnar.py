"""Columnar list-mode decoder.

Decodes Pixie-16 list-mode data into one typed array per field
instead of one Python object per event. The walk over the event
headers and the decoding are done either by the Rust extension
``pixie16._native`` or, if that is not available, by the numpy
backend in ``_python_backend.py``. Both give identical results;
:data:`BACKEND` says which one is used. Set the environment variable
``PIXIE16_PURE_PYTHON=1`` to force the numpy backend.

Everything else (tables, DataFrames, joining files, streaming and
error messages) lives here and is shared by both backends.
"""

# Python 3.15+ imports pandas when it is first used (PEP 810), so reading
# data into pyarrow tables does not load it; older versions ignore
# __lazy_modules__.
__lazy_modules__ = ["pandas"]

from collections import defaultdict
from collections.abc import Iterable, Iterator
import os
from pathlib import Path
import warnings

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc

from . import _python_backend
from ._python_backend import (
    ERROR_EVENT_LENGTH,
    ERROR_HEADER_LENGTH,
    ERROR_INCONSISTENT,
    TABLE_SIZE,
)
from .errors import CorruptDataError, PartialEventWarning

__all__ = [
    "BACKEND",
    "DecodeResult",
    "CorruptDataError",
    "PartialEventWarning",
    "StreamDecoder",
    "decode",
    "data_rate_from_file",
    "data_rate_per_channel_from_file",
    "decode_files",
    "read_list_mode_data",
    "take_traces",
    "timestamps_and_sizes_from_files_generator",
    "timestamps_sizes_and_channel_from_files_generator",
    "traces",
]


def _load_backend():
    if os.environ.get("PIXIE16_PURE_PYTHON", "") not in ("", "0"):
        return "python", _python_backend.decode_words
    try:
        from pixie16 import _native
    except ImportError:
        return "python", _python_backend.decode_words
    return "rust", _native.decode_words


BACKEND, _decode_words = _load_backend()
"""Which backend decodes the data: ``"rust"`` or ``"python"``."""


# column names and types; the order is the order of the output columns
BASE_COLUMNS = {
    "channel": np.uint8,
    "crate": np.uint8,
    "slot": np.uint8,
    "timestamp": np.uint64,
    "CFD_fraction": np.float64,
    "energy": np.uint16,
    "CFD_error": np.bool_,
    "pileup": np.bool_,
    "trace_flag": np.bool_,
}
# optional groups of columns: name -> (flag in the backend result, columns)
GROUPS = {
    "esum": (
        "has_esum",
        {
            "Esum_trailing": np.uint32,
            "Esum_leading": np.uint32,
            "Esum_gap": np.uint32,
            "baseline": np.float32,
        },
    ),
    "qdc": ("has_qdc", {f"QDCSum{i}": np.uint32 for i in range(8)}),
    "ext": ("has_ext", {"ext_timestamp": np.uint64}),
}
# internal columns, not part of tables or DataFrames
LENGTH_COLUMNS = {"header_length": np.uint8, "event_length": np.uint16}

TRACE_TYPE = pa.large_list(pa.uint16())

_OUT_OF_ORDER_HINT = (
    "A possible reason for this error is that the data is corrupt or that "
    "the files are not in the same order as received from the pixie."
)


def _as_words(words) -> np.ndarray:
    """Return the input as a contiguous 1-D little-endian uint32 array.

    Does not copy if the input already is one (for example a memmap).
    """
    if isinstance(words, bytes | bytearray | memoryview):
        words = np.frombuffer(words, dtype=np.uint8)
    words = np.asarray(words)
    if words.ndim != 1:
        raise ValueError("words must be a 1-D array")
    if words.dtype.itemsize == 1 and words.dtype.kind == "u":
        if len(words) % 4:
            raise ValueError("the number of bytes must be a multiple of 4")
        words = words.view("<u4")
    if words.dtype != np.dtype("<u4"):
        if words.dtype.kind not in "ui":
            raise TypeError(f"words must be uint32, not {words.dtype}")
        words = words.astype("<u4")
    return np.ascontiguousarray(words)


def _check_clock(clock_ns) -> int:
    if int(clock_ns) != clock_ns or clock_ns <= 0:
        raise ValueError(f"clock_ns must be a positive integer, not {clock_ns}")
    return int(clock_ns)


def _error_message(error: tuple, offset: int, where: str, crate_slot_channel):
    kind, _, h, e, expected_h, expected_e = error
    if kind == ERROR_HEADER_LENGTH:
        return (
            f"Corrupt event header at word {offset}{where}: invalid header "
            f"length {h} (event length {e}). {_OUT_OF_ORDER_HINT}"
        )
    if kind == ERROR_EVENT_LENGTH:
        return (
            f"Corrupt event header at word {offset}{where}: event length {e} "
            f"is shorter than the header length {h}. {_OUT_OF_ORDER_HINT}"
        )
    assert kind == ERROR_INCONSISTENT
    crate, slot, channel = crate_slot_channel
    return (
        f"Inconsistent event at word {offset}{where}: crate {crate}, slot "
        f"{slot}, channel {channel} has header length {h} and event length "
        f"{e}, but earlier events of this channel had header length "
        f"{expected_h} and event length {expected_e}. Within a run, all "
        "events of a channel have the same length, so the data may be "
        "corrupt, files from different runs may have been combined, or "
        "files may be in the wrong order. Use check_consistency=False to "
        "read data with different settings anyway."
    )


def _raise(error: tuple, words: np.ndarray, base_offset=0, filename=None):
    offset = error[1]
    w0 = int(words[offset])
    location = (w0 >> 8) & 0xF, (w0 >> 4) & 0xF, w0 & 0xF
    where = f" of {filename}" if filename is not None else ""
    message = _error_message(error, base_offset + offset, where, location)
    raise CorruptDataError(message, base_offset + offset)


class DecodeResult:
    """Decoded events, one numpy array per field.

    Attributes
    ----------
    columns
        ``{name: numpy array}`` for every field, including
        ``header_length`` and ``event_length``. Columns of groups that
        only some events have hold 0 for the other events; ``valid``
        says which entries are real.
    valid
        ``{group: bool array}`` for the optional groups ``"esum"``,
        ``"qdc"``, ``"ext"`` and ``"trace"`` that are part of the
        result.
    trace_values, trace_offsets
        All trace samples (uint16) and the int64 offsets of each
        event's samples in them (``n + 1`` entries), or None if no
        trace group is part of the result.
    consumed
        Number of words used by the decoded (complete) events.
    """

    def __init__(self, columns, valid, trace_values, trace_offsets, consumed):
        self.columns = columns
        self.valid = valid
        self.trace_values = trace_values
        self.trace_offsets = trace_offsets
        self.consumed = consumed
        self._table = None

    def __len__(self) -> int:
        return len(self.columns["channel"])

    @property
    def groups(self) -> list[str]:
        """The optional groups that are part of this result."""
        return list(self.valid)

    @classmethod
    def _from_backend(cls, raw: dict, all_groups: bool) -> "DecodeResult":
        n = raw["n"]
        columns = {name: raw[name] for name in BASE_COLUMNS}
        columns.update({name: raw[name] for name in LENGTH_COLUMNS})
        valid = {}
        for group, (flag, names) in GROUPS.items():
            if flag in raw:
                valid[group] = raw[flag]
                columns.update({name: raw[name] for name in names})
            elif all_groups:
                valid[group] = np.zeros(n, dtype=bool)
                columns.update(
                    {name: np.zeros(n, dtype=t) for name, t in names.items()}
                )
        trace_values = trace_offsets = None
        if "has_trace" in raw:
            valid["trace"] = raw["has_trace"]
            trace_values = raw["trace_values"]
            trace_offsets = raw["trace_offsets"]
        elif all_groups:
            valid["trace"] = np.zeros(n, dtype=bool)
            trace_values = np.zeros(0, dtype=np.uint16)
            trace_offsets = np.zeros(n + 1, dtype=np.int64)
        return cls(columns, valid, trace_values, trace_offsets, raw["consumed"])

    def _trace_array(self) -> pa.Array:
        return pa.LargeListArray.from_arrays(
            pa.array(self.trace_offsets),
            pa.array(self.trace_values),
            mask=pa.array(~self.valid["trace"]),
        )

    @property
    def table(self) -> pa.Table:
        """The events as a pyarrow Table (without the length columns).

        Optional groups that only some events have are nullable.
        Numeric columns share memory with ``columns``.
        """
        if self._table is None:
            arrays = {}
            for name in BASE_COLUMNS:
                arrays[name] = pa.array(self.columns[name])
            for group, (_, names) in GROUPS.items():
                if group not in self.valid:
                    continue
                valid = self.valid[group]
                all_valid = valid.all()
                for name in names:
                    if all_valid:
                        arrays[name] = pa.array(self.columns[name])
                    elif not valid.any():
                        arrays[name] = pa.nulls(
                            len(self), pa.from_numpy_dtype(names[name])
                        )
                    else:
                        arrays[name] = pa.array(self.columns[name], mask=~valid)
            if "trace" in self.valid:
                arrays["trace"] = self._trace_array()
            self._table = pa.table(arrays)
        return self._table

    def to_pandas(self) -> pd.DataFrame:
        """The events as a DataFrame (without the length columns).

        Columns of groups that only some events have use pandas masked
        dtypes (``UInt32``, ``Float32``, ``UInt64``). The ``trace``
        column has an Arrow ``large_list<uint16>`` dtype.
        """
        data = {name: self.columns[name] for name in BASE_COLUMNS}
        for group, (_, names) in GROUPS.items():
            if group not in self.valid:
                continue
            valid = self.valid[group]
            all_valid = valid.all()
            for name in names:
                values = self.columns[name]
                if all_valid:
                    data[name] = values
                elif values.dtype.kind == "f":
                    data[name] = pd.arrays.FloatingArray(values, ~valid)
                else:
                    data[name] = pd.arrays.IntegerArray(values, ~valid)
        if "trace" in self.valid:
            data["trace"] = pd.arrays.ArrowExtensionArray(self._trace_array())
        return pd.DataFrame(data, copy=False)


def _concat(results: list[DecodeResult]) -> DecodeResult:
    """Join decode results (for example of several files) into one."""
    results = [r for r in results if len(r)] or results[:1]
    if len(results) == 1:
        return results[0]
    groups = [
        g for g in ["esum", "qdc", "ext", "trace"] if any(g in r.valid for r in results)
    ]
    columns = {}
    for name in [*BASE_COLUMNS, *LENGTH_COLUMNS]:
        columns[name] = np.concatenate([r.columns[name] for r in results])
    valid = {}
    for group in groups:
        valid[group] = np.concatenate(
            [r.valid.get(group, np.zeros(len(r), dtype=bool)) for r in results]
        )
        if group == "trace":
            continue
        for name, dtype in GROUPS[group][1].items():
            columns[name] = np.concatenate(
                [
                    r.columns[name] if group in r.valid else np.zeros(len(r), dtype)
                    for r in results
                ]
            )
    trace_values = trace_offsets = None
    if "trace" in groups:
        values, offsets, start = [], [np.zeros(1, dtype=np.int64)], 0
        for r in results:
            if r.trace_offsets is None:
                offsets.append(np.full(len(r), start, dtype=np.int64))
                continue
            values.append(r.trace_values)
            offsets.append(r.trace_offsets[1:] + start)
            start += int(r.trace_offsets[-1])
        trace_values = (
            np.concatenate(values) if values else np.zeros(0, dtype=np.uint16)
        )
        trace_offsets = np.concatenate(offsets)
    consumed = sum(r.consumed for r in results)
    return DecodeResult(columns, valid, trace_values, trace_offsets, consumed)


def _new_table() -> np.ndarray:
    return np.zeros(TABLE_SIZE, dtype=np.uint32)


def _decode(
    words: np.ndarray,
    clock_ns: int,
    table: np.ndarray,
    check_consistency: bool,
    max_events: int | None,
    all_groups: bool,
    base_offset: int = 0,
    filename=None,
) -> DecodeResult:
    raw = _decode_words(words, clock_ns, table, check_consistency, max_events)
    if raw["error"] is not None:
        _raise(raw["error"], words, base_offset, filename)
    return DecodeResult._from_backend(raw, all_groups)


def decode(
    words,
    *,
    clock_ns: int = 10,
    check_consistency: bool = True,
    max_events: int | None = None,
    all_groups: bool = False,
) -> DecodeResult:
    """Decode list-mode data words into columns.

    Parameters
    ----------
    words
        1-D uint32 array (for example a memmap; it is not copied) or
        bytes. An incomplete event at the end is not decoded; check
        ``consumed`` on the result.
    clock_ns
        Length of a timestamp tick in ns (10 for 100 MHz modules).
    check_consistency
        Raise :class:`CorruptDataError` if a channel's header or event
        length differs from its first event.
    max_events
        Decode at most this many events.
    all_groups
        Include all optional column groups, even if no event has them
        (they are then all-null). By default, only groups that are
        present in the data are included.

    Raises
    ------
    CorruptDataError
        If an event header is impossible or inconsistent.
    """
    words = _as_words(words)
    return _decode(
        words,
        _check_clock(clock_ns),
        _new_table(),
        check_consistency,
        max_events,
        all_groups,
    )


class StreamDecoder:
    """Decode list-mode data that arrives in chunks.

    Words of an incomplete event at the end of a chunk are held back
    and put in front of the next chunk. Every table returned by
    :meth:`pop` has the same columns: all optional groups are always
    present (and all-null if no event has them), so the tables can be
    concatenated or appended to one parquet file. The per-channel
    consistency check covers all chunks.

    >>> d = StreamDecoder()
    >>> d.put(words)  # doctest: +SKIP
    >>> table = d.pop()  # doctest: +SKIP
    """

    def __init__(self, clock_ns: int = 10, check_consistency: bool = True):
        self.clock_ns = _check_clock(clock_ns)
        self.check_consistency = check_consistency
        self._table = _new_table()
        self._pending = []
        self._leftover = np.zeros(0, dtype=np.uint32)
        self._position = 0  # stream position (in words) of the leftover

    def put(self, words) -> None:
        """Add a chunk of data. The data is copied."""
        words = _as_words(words)
        if len(words):
            self._pending.append(words.copy())

    @property
    def leftover(self) -> int:
        """Number of words held back (0 at a clean end of a run)."""
        return len(self._leftover) + sum(len(p) for p in self._pending)

    def pop_result(self) -> DecodeResult:
        """Decode all complete events so far and return a DecodeResult."""
        if self._pending:
            words = np.concatenate([self._leftover, *self._pending])
            self._pending = []
        else:
            words = self._leftover
        result = _decode(
            words,
            self.clock_ns,
            self._table,
            self.check_consistency,
            None,
            True,
            base_offset=self._position,
        )
        self._leftover = words[result.consumed :].copy()
        self._position += result.consumed
        return result

    def pop(self) -> pa.Table:
        """Decode all complete events so far and return them as a table."""
        return self.pop_result().table


def _to_tuple(files) -> tuple:
    if isinstance(files, str | Path):
        return (files,)
    return tuple(files)


def _file_words(filename) -> tuple[np.ndarray, int]:
    """Memory map a file as uint32 words; also return the extra bytes."""
    size = Path(filename).stat().st_size
    n = size // 4
    if n == 0:
        return np.zeros(0, dtype=np.uint32), size
    return np.memmap(filename, dtype="<u4", mode="r", shape=(n,)), size % 4


def decode_files(
    files,
    *,
    clock_ns: int = 10,
    max_events: int | None = None,
    check_consistency: bool = True,
) -> DecodeResult:
    """Decode one or more files as one continuous stream.

    See :func:`read_list_mode_data`, which returns a DataFrame instead.
    """
    clock_ns = _check_clock(clock_ns)
    files = _to_tuple(files)
    table = _new_table()
    results = []
    leftover = np.zeros(0, dtype=np.uint32)
    leftover_file, leftover_offset = None, 0
    remaining = max_events

    def run(words, base_offset, filename):
        nonlocal remaining
        r = _decode(
            words,
            clock_ns,
            table,
            check_consistency,
            remaining,
            False,
            base_offset,
            filename,
        )
        if remaining is not None:
            remaining -= len(r)
        results.append(r)
        return r

    leftover_bytes = 0
    for index, filename in enumerate(files):
        if remaining == 0:
            break
        last = index == len(files) - 1
        words, extra_bytes = _file_words(filename)
        if extra_bytes and not last:
            raise CorruptDataError(
                f"The size of {filename} is not a multiple of 4 bytes.", 0
            )
        if last:
            leftover_bytes = extra_bytes
        if not len(words):
            continue
        start = 0
        if len(leftover):
            # an event that started in an earlier file
            w0 = int(leftover[0])
            need = max(((w0 >> 17) & 0x3FFF) - len(leftover), 0)
            if need > len(words):
                leftover = np.concatenate([leftover, words])
                continue
            piece = np.concatenate([leftover, words[:need]])
            r = run(piece, leftover_offset, leftover_file)
            if r.consumed != len(piece) and remaining != 0:
                # not possible: a corrupt header raises
                raise AssertionError("event spanning files was not decoded")
            start = need
            leftover = np.zeros(0, dtype=np.uint32)
            if remaining == 0:
                break
        r = run(words[start:], start, filename)
        leftover = np.array(words[start + r.consumed :])
        leftover_file, leftover_offset = filename, start + r.consumed
    leftover_bytes += 4 * len(leftover)
    if remaining != 0 and leftover_bytes:
        warnings.warn(
            f"{leftover_bytes} bytes at the end of the data do not form a "
            "complete event and were ignored.",
            PartialEventWarning,
            stacklevel=3,
        )
    if not results:
        raw = _decode_words(np.zeros(0, dtype=np.uint32), clock_ns, table, False, None)
        return DecodeResult._from_backend(raw, False)
    return _concat(results)


def read_list_mode_data(
    files,
    *,
    clock_ns: int = 10,
    max_events: int | None = None,
    check_consistency: bool = True,
) -> pd.DataFrame:
    """Read list-mode binary files into a DataFrame.

    Parameters
    ----------
    files
        A path or an iterable of paths. The files are read as one
        continuous stream, in the given order (the order in which the
        data was taken), so events split across two files are joined.
    clock_ns
        Length of a timestamp tick in ns (10 for 100 MHz modules).
        ``timestamp`` is given in ns.
    max_events
        Read at most this many events.
    check_consistency
        Within a run, all events of a channel have the same header and
        event length. If an event does not, a
        :class:`CorruptDataError` is raised. Use False to read files
        with different settings in one call.

    Returns
    -------
    One row per event, in file order. Column groups that no event has
    (energy sums, QDC sums, external timestamp, trace) are left out;
    groups that only some events have use nullable dtypes.

    A partial event at the end of the last file is ignored with a
    :class:`PartialEventWarning`.
    """
    result = decode_files(
        files,
        clock_ns=clock_ns,
        max_events=max_events,
        check_consistency=check_consistency,
    )
    return result.to_pandas()


def _trace_column(data) -> pa.Array:
    """The trace column of a DataFrame or pyarrow Table as one Arrow array."""
    if isinstance(data, pd.DataFrame):
        if "trace" not in data.columns:
            raise KeyError("the data has no trace column")
        column = pa.array(data["trace"].array)
    else:
        column = data.column("trace")
    if isinstance(column, pa.ChunkedArray):
        column = column.combine_chunks()
    return column


def _channel_column(data) -> np.ndarray:
    if isinstance(data, pd.DataFrame):
        return data["channel"].to_numpy()
    return data.column("channel").to_numpy()


def take_traces(data, rows) -> pa.Array:
    """Take trace rows into a new Arrow ``large_list<uint16>`` array.

    ``rows`` is an int array of row numbers (not index labels); entries
    of -1 give a null trace. This is cheap and meant for building trace
    columns of grouped output.
    """
    column = _trace_column(data)
    rows = np.asarray(rows, dtype=np.int64)
    indices = pa.array(rows, mask=rows < 0)
    return column.take(indices)


def _to_2d(column: pa.Array, fill: int):
    """Turn a list array whose entries have one length into a 2-D array."""
    n = len(column)
    valid = column.is_valid().to_numpy(zero_copy_only=False)
    lengths = pc.list_value_length(column).fill_null(0).to_numpy()
    distinct = np.unique(lengths[valid]).astype(np.int64)
    if len(distinct) > 1:
        return None
    length = int(distinct[0]) if len(distinct) else 0
    out = np.full((n, length), fill, dtype=np.uint16)
    if valid.any():
        values = pc.list_flatten(column.filter(pa.array(valid)))
        out[valid] = values.to_numpy(zero_copy_only=False).reshape(-1, length)
    return out


def traces(data, *, rows=None, channel=None, by_channel=False, fill=0):
    """Return traces as a 2-D uint16 array of shape (n, trace length).

    Parameters
    ----------
    data
        DataFrame from :func:`read_list_mode_data` or a table from
        :class:`DecodeResult`/:class:`StreamDecoder`.
    rows
        Select these rows (row numbers, not index labels). Entries of
        -1, and events without a trace, give a row filled with ``fill``.
    channel
        Select the events of this channel (all events if neither
        ``rows`` nor ``channel`` is given).
    by_channel
        Return ``{channel: 2-D array}`` instead. Use this if the
        channels have different trace lengths.

    Raises
    ------
    ValueError
        If the selected traces have different lengths (and
        ``by_channel`` is False).
    """
    channels = _channel_column(data)
    if rows is None:
        rows = np.arange(len(channels))
        if channel is not None:
            rows = rows[channels == channel]
    else:
        rows = np.asarray(rows, dtype=np.int64)
        if channel is not None:
            rows = rows[(rows >= 0) & (channels[np.maximum(rows, 0)] == channel)]
    column = _trace_column(data)

    if by_channel:
        rows = rows[rows >= 0]
        out = {}
        for ch in np.unique(channels[rows]):
            selected = column.take(pa.array(rows[channels[rows] == ch]))
            out[int(ch)] = _to_2d(selected, fill)
            if out[int(ch)] is None:
                raise ValueError(f"the traces of channel {ch} have different lengths")
        return out

    selected = column.take(pa.array(rows, mask=rows < 0))
    out = _to_2d(selected, fill)
    if out is None:
        raise ValueError(
            "the selected traces have different lengths; select one channel "
            "or use by_channel=True"
        )
    return out


def _lengths_and_timestamps(files):
    result = decode_files(files, check_consistency=False)
    return result.columns


def timestamps_sizes_and_channel_from_files_generator(
    files,
) -> Iterator[tuple[int, int, int]]:
    """Yield (channel, timestamp in ns, event length in words) per event."""
    columns = _lengths_and_timestamps(files)
    yield from zip(
        columns["channel"].tolist(),
        columns["timestamp"].tolist(),
        columns["event_length"].tolist(),
    )


def timestamps_and_sizes_from_files_generator(files) -> Iterator[tuple[int, int]]:
    """Yield (timestamp in ns, event length in words) per event."""
    columns = _lengths_and_timestamps(files)
    yield from zip(columns["timestamp"].tolist(), columns["event_length"].tolist())


def _rates(seconds: np.ndarray, words: np.ndarray) -> dict:
    if not len(seconds):
        return {}
    unique, inverse = np.unique(seconds, return_inverse=True)
    total = np.bincount(inverse, weights=words.astype(np.float64))
    # 32 bits per word, MiB = 1024 * 1024 bytes
    return {int(s): float(w) * 4 / (1024 * 1024) for s, w in zip(unique, total)}


def data_rate_from_file(files: Iterable) -> dict[int, float]:
    """Data rate in MiB/s for each second of the data set.

    Returns ``{second: MiB/s}`` (empty if there are no events).
    """
    columns = _lengths_and_timestamps(files)
    seconds = columns["timestamp"] // np.uint64(1_000_000_000)
    return _rates(seconds, columns["event_length"])


def data_rate_per_channel_from_file(files: Iterable) -> dict[int, dict[int, float]]:
    """Data rate in MiB/s per channel: ``{channel: {second: MiB/s}}``."""
    columns = _lengths_and_timestamps(files)
    seconds = columns["timestamp"] // np.uint64(1_000_000_000)
    out = defaultdict(dict)
    channels = columns["channel"]
    for ch in np.unique(channels):
        sel = channels == ch
        out[int(ch)] = _rates(seconds[sel], columns["event_length"][sel])
    return dict(out)
