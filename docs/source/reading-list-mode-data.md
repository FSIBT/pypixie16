# Reading list-mode data

The Pixie-16 writes list-mode data as a stream of events: a header of
4 to 18 32-bit words (channel, timestamp, CFD, energy and, depending on
the settings, energy sums, QDC sums and an external timestamp),
followed by an optional trace. `pixie16.read` decodes this data into
one array per field ("columnar"), which is much faster and uses much
less memory than one Python object per event.

## Reading files

```python
import pixie16.read

data = pixie16.read.read_list_mode_data(files)
```

`files` is a path or a list of paths. The files are read as one
continuous stream, in the given order, so an event that was split
across two files is joined. The files must be in the order in which
the data was taken. The result is a pandas DataFrame with one row per
event, in file order:

| column | dtype | content |
| --- | --- | --- |
| `channel`, `crate`, `slot` | uint8 | |
| `timestamp` | uint64 | in ns (`clock_ns` times the 48-bit timestamp) |
| `CFD_fraction` | float64 | CFD fractional time (0 if `CFD_error`) |
| `energy` | uint16 | |
| `CFD_error`, `pileup`, `trace_flag` | bool | |
| `Esum_trailing`, `Esum_leading`, `Esum_gap` | uint32 | raw energy sums |
| `baseline` | float32 | |
| `QDCSum0` … `QDCSum7` | uint32 | QDC sums |
| `ext_timestamp` | uint64 | external timestamp (raw counts) |
| `trace` | `large_list<uint16>` (Arrow) | ADC samples |

The energy-sum, QDC, external-timestamp and trace columns are left out
if no event in the data has them. If only some events have them (for
example, only some channels record traces), the columns use pandas'
nullable dtypes (`UInt32`, `Float32`, `UInt64`) and events without the
data have a null (`pd.NA`) there.

Options:

- `clock_ns` (default 10): length of a timestamp tick in ns, an integer
- `max_events`: read at most this many events
- `check_consistency` (default True): see [Corrupt data](#corrupt-data)

A partial event at the end of the last file (for example, from a run
that was stopped while writing) is ignored with a
`PartialEventWarning`.

## Traces

The trace column holds Arrow lists, which pandas shows as arrays.
`pixie16.read.traces` turns them into a 2-D numpy array, one row per
event:

```python
t = pixie16.read.traces(data, channel=3)        # all events of channel 3
t = pixie16.read.traces(data, rows=[0, 5, 9])   # rows by position
by_channel = pixie16.read.traces(data, by_channel=True)  # {channel: 2-D array}
```

Selected traces must all have the same length; use `by_channel=True`
if the channels record different trace lengths. Events without a
trace give a row filled with `fill` (default 0).

## Lower-level functions

- `decode(words)` decodes a numpy array of 32-bit words (or `bytes`)
  and returns a `DecodeResult` with the columns as numpy arrays;
  `.table` gives a pyarrow Table and `.to_pandas()` a DataFrame.
- `decode_files(files)` is like `read_list_mode_data`, but returns a
  `DecodeResult`.
- `StreamDecoder` decodes data that arrives in pieces (for example from
  a live run): `put(words)` adds data, `pop()` returns the complete
  events so far as a pyarrow Table and keeps an incomplete event at the
  end for the next call.

## Corrupt data

The event length and header length in each header say where the next
event starts. If they are invalid, for example because a file is
missing, the files are in the wrong order or the data is corrupt, the
reader raises `CorruptDataError` (a subclass of `KeyError` and
`ValueError`). Its message names the file and the word offset, and
`error.offset` gives the position of the event in 32-bit words (within
its file when reading files).

Within a run, all events of a channel have the same header length and
event length. With `check_consistency=True` (the default), the reader
also raises `CorruptDataError` if an event does not match the earlier
events of its channel. This catches most corrupt data that still has
valid lengths. To read files that were taken with different settings in
one call, use `check_consistency=False`.

## Backends

The decoder has two backends that give identical results: a compiled
Rust extension (`pixie16._native`), which is included in the wheels for
Linux, Windows and macOS, and a numpy fallback, which is used where the
extension is not available. `pixie16.read.BACKEND` says which one is in
use. The Rust backend decodes 1–3 GB/s; the numpy backend is about as
fast if all events have the same length (for example, header-only data
or the same trace length on all channels) and about 100–150 MB/s
otherwise.

Set the environment variable `PIXIE16_PURE_PYTHON=1` before importing
pixie16 to use the numpy backend even if the extension is available.

## Pipeline

The pipeline tasks in `pixie16.pipeline.tasks` pass tables of events
between processes:

- `LoadFiles` (offline) reads files and sends `pyarrow.Table`s of at
  most `batch_size` events.
- `ConvertToEvents` (live) decodes the raw data of each module and
  sends a dictionary module → table; `PickSingleModule` picks the table
  of one module.
- `SortEvents` adds a `chunk_timestamp` column, the Unix time of each
  event in s (following clock resets, see `pixie16.pipeline.UnixTime`),
  and sends the events sorted by it.
- `GatherEvents` joins tables until it has `size` events.

All tables have the columns of `StreamDecoder` (all optional groups are
present, null where an event does not have them), so they can be
joined with `pyarrow.concat_tables`. A task that receives a table can
use the columns directly (`table.column("energy").to_numpy()`), or
convert it with `table.to_pandas()` or `table.to_pylist()`. Empty tables
are not sent.

`pixie16.live.LiveDataReader` decodes live data in a thread and calls
its table callbacks (`add_table_callback`) with a table of the new
events.

The per-event reader of earlier versions (`Event`,
`ListModeDataReader`, `StreamReader`, `FileReader`,
`events_from_files_generator`) was removed in version 5.0; use
`read_list_mode_data`, `decode_files` or `StreamDecoder` instead.
`data_rate_from_file`, `data_rate_per_channel_from_file` and the
timestamp generators use the columnar decoder.

## Grouping hits

`pixie16.group.Grouper` collects time-sorted hits on different channels
that are close in time into groups (coincidences), table by table.
Which sets of channels make a complete group is up to you: give a
function that gets the channels of a group as a `frozenset`, or the
table that `allowed_from` builds from it.

```python
import numpy as np
import pixie16.read
from pixie16.group import Grouper

table = pixie16.read.decode_files(files).table
table = table.take(np.argsort(table["timestamp"].to_numpy(), kind="stable"))

def complete(channels):
    # the alpha, all four corners, and one of the two gammas
    return 9 in channels and {12, 13, 14, 15} <= channels and len(channels & {4, 5}) == 1

grouper = Grouper([9, 4, 5, 12, 13, 14, 15], complete, time_window=1200)
result = grouper.add(table)
alpha = result.index[:, 9]  # row of the alpha of each group
energy = result.rows["energy"].to_numpy()[alpha]
print(result.stats)
```

For each hit in order: a complete group is closed when the next hit
arrives; a hit on a channel that is already in the group, or more than
`time_window` (ns) after the earliest hit of the group, drops the
group; then the hit is added. A complete group is also closed at the
end of each table, and an unfinished one is continued with the next
table: its rows are put in front of the next table in `result.rows`,
so all columns, traces included, are kept. With
`extend=Extend(channels, window, reference)`, a complete group takes
more hits on `channels` (for example, several gammas) as long as they
are within `window` of the hit on channel `reference` (or of the
earliest hit). `result.index` has one row per group and one column
per channel: the row in `result.rows`, or -1. `result.stats` counts the
hits, the groups closed and the groups dropped, with the names the
ROOTS groupers use.

Like the decoder, the grouper is written in Rust (about 100 million
hits/s) with a pure-Python fallback (`pixie16.group.BACKEND`).
