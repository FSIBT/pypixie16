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

## Other readers

`events_from_files_generator`, `ListModeDataReader`, `StreamReader` and
`FileReader` still return one `Event` object per event; they will be
replaced by the columnar decoder in a later version.
`data_rate_from_file`, `data_rate_per_channel_from_file` and the
timestamp generators use the columnar decoder.
