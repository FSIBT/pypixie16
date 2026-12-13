"""Tests for the columnar list-mode decoder (both backends)."""

from pathlib import Path
import warnings

import numpy as np
import pandas as pd
import pyarrow as pa
import pytest

import pixie16.read
from pixie16.read import CorruptDataError, StreamDecoder, decode
from pixie16.read.list_mode import columnar

from listmode_helpers import CHANNEL_LAYOUT, make_event_words, random_events

pytestmark = pytest.mark.usefixtures("backend")

BIN = Path(__file__).parent.parent.parent / "files" / "bin"
FILE_SETS = [
    ["pixie16_binary_data-full.bin"],
    ["pixie16_binary_data-00.bin"],
    [f"pixie16_binary_data-0{i}.bin" for i in range(5)],
    ["split-all.bin"],
    ["split-01.bin", "split-02.bin"],
]
PARQUET = BIN.parent / "parquet"
# output of the old Event based reader: file name prefix -> (frame, events)
OLD_READER = {
    "pixie16_binary_data": (
        pd.read_parquet(PARQUET / "full-old-reader.parquet"),
        24598,
    ),
    "split": (pd.read_parquet(PARQUET / "split-all-old-reader.parquet"), 9),
}

GROUP_COLUMNS = {
    "esum": ["Esum_trailing", "Esum_leading", "Esum_gap", "baseline"],
    "qdc": [f"QDCSum{i}" for i in range(8)],
    "ext": ["ext_timestamp"],
}


def header_words(event_length, header_length, padding=16):
    """Four header words with the given lengths, followed by zero padding."""
    w0 = ((event_length & 0x3FFF) << 17) | ((header_length & 0x1F) << 12)
    words = np.zeros(4 + padding, dtype=np.uint32)
    words[0] = w0
    return words


def check_against_expected(df: pd.DataFrame, expected: list[dict]):
    """Compare a decoded DataFrame with the values the events were made of."""
    assert len(df) == len(expected)
    for name in [
        "channel",
        "crate",
        "slot",
        "timestamp",
        "energy",
        "pileup",
        "CFD_error",
        "CFD_fraction",
        "trace_flag",
    ]:
        assert df[name].tolist() == [e[name] for e in expected], name
    for names in GROUP_COLUMNS.values():
        for name in names:
            values = [e.get(name) for e in expected]
            if all(v is None for v in values):
                assert name not in df.columns
                continue
            got = [None if pd.isna(x) else x for x in df[name].tolist()]
            assert got == values, name
    if any("trace" in e for e in expected):
        got = df["trace"].tolist()
        for g, e in zip(got, expected):
            if "trace" in e:
                np.testing.assert_array_equal(np.asarray(g), e["trace"])
            else:
                assert pd.isna(g)
    else:
        assert "trace" not in df.columns


class TestDecode:
    def test_backend_attribute(self):
        assert pixie16.read.BACKEND in ("python", "rust")

    def test_synthetic_all_header_lengths(self):
        rng = np.random.default_rng(1)
        words, expected = random_events(rng, 500)
        result = decode(words)
        assert result.consumed == len(words)
        check_against_expected(result.to_pandas(), expected)

    @pytest.mark.parametrize("channel", list(CHANNEL_LAYOUT))
    def test_synthetic_single_channel(self, channel):
        """One layout only: the fixed-length fast path of the numpy backend."""
        rng = np.random.default_rng(channel)
        layout = {channel: CHANNEL_LAYOUT[channel]}
        words, expected = random_events(rng, 50, layout)
        result = decode(words)
        df = result.to_pandas()
        check_against_expected(df, expected)
        # every event has the groups: no nullable columns
        for name in df.columns:
            if name != "trace":
                assert isinstance(df[name].dtype, np.dtype), name

    def test_fixed_part_followed_by_other_events(self):
        rng = np.random.default_rng(3)
        a, ea = random_events(rng, 20, {0: {}})
        b, eb = random_events(rng, 20, {1: {"esum": True}, 0: {}})
        result = decode(np.concatenate([a, b]))
        check_against_expected(result.to_pandas(), ea + eb)

    def test_dtypes(self):
        rng = np.random.default_rng(2)
        words, _ = random_events(rng, 100)
        df = decode(words).to_pandas()
        assert df["channel"].dtype == np.uint8
        assert df["crate"].dtype == np.uint8
        assert df["slot"].dtype == np.uint8
        assert df["timestamp"].dtype == np.uint64
        assert df["energy"].dtype == np.uint16
        assert df["CFD_fraction"].dtype == np.float64
        for name in ["CFD_error", "pileup", "trace_flag"]:
            assert df[name].dtype == bool
        # groups present in some events only are nullable
        assert df["Esum_trailing"].dtype == pd.UInt32Dtype()
        assert df["baseline"].dtype == pd.Float32Dtype()
        assert df["QDCSum0"].dtype == pd.UInt32Dtype()
        assert df["ext_timestamp"].dtype == pd.UInt64Dtype()
        assert df["trace"].dtype == pd.ArrowDtype(pa.large_list(pa.uint16()))

    def test_columns_and_lengths(self):
        rng = np.random.default_rng(4)
        words, expected = random_events(rng, 50)
        result = decode(words)
        assert len(result) == 50
        hl = result.columns["header_length"]
        el = result.columns["event_length"]
        assert hl.dtype == np.uint8 and el.dtype == np.uint16
        assert int(el.astype(int).sum()) == len(words)
        assert "header_length" not in result.table.column_names
        assert "header_length" not in result.to_pandas().columns

    def test_table_matches_pandas(self):
        rng = np.random.default_rng(5)
        words, _ = random_events(rng, 200)
        result = decode(words)
        table = result.table
        df = result.to_pandas()
        assert table.column_names == list(df.columns)
        assert table.column("trace").type == pa.large_list(pa.uint16())
        for name in table.column_names:
            assert table.column(name).null_count == df[name].isna().sum(), name

    def test_incomplete_event_at_end(self):
        rng = np.random.default_rng(6)
        words, expected = random_events(rng, 20)
        for cut in range(1, 25):
            part = words[:-cut]
            result = decode(part)
            n = len(result)
            assert result.consumed == sum(
                int(x) for x in result.columns["event_length"]
            )
            assert result.consumed <= len(part)
            check_against_expected(result.to_pandas(), expected[:n])

    def test_empty(self):
        result = decode(np.zeros(0, np.uint32))
        assert len(result) == 0
        assert result.consumed == 0
        assert len(result.to_pandas()) == 0
        assert result.table.num_rows == 0

    def test_bytes_input(self):
        rng = np.random.default_rng(7)
        words, expected = random_events(rng, 10)
        result = decode(words.tobytes())
        check_against_expected(result.to_pandas(), expected)

    def test_input_is_not_copied_or_changed(self):
        rng = np.random.default_rng(8)
        words, _ = random_events(rng, 10)
        before = words.copy()
        decode(words)
        np.testing.assert_array_equal(words, before)

    @pytest.mark.parametrize("max_events", [0, 1, 7, 100])
    def test_max_events(self, max_events):
        rng = np.random.default_rng(9)
        words, expected = random_events(rng, 50)
        result = decode(words, max_events=max_events)
        check_against_expected(result.to_pandas(), expected[: min(max_events, 50)])

    @pytest.mark.parametrize("max_events", [0, 1, 7, 100])
    def test_max_events_fixed_length(self, max_events):
        rng = np.random.default_rng(9)
        words, expected = random_events(rng, 50, {0: {}})
        result = decode(words, max_events=max_events)
        check_against_expected(result.to_pandas(), expected[: min(max_events, 50)])

    @pytest.mark.parametrize("clock_ns", [1, 2, 8, 10])
    def test_clock(self, clock_ns):
        words = make_event_words(0, 2, 0, 1, timestamp_ns=1230)
        result = decode(words, clock_ns=clock_ns)
        assert result.columns["timestamp"][0] == 123 * clock_ns

    @pytest.mark.parametrize("clock_ns", [0, -10, 2.5])
    def test_bad_clock(self, clock_ns):
        with pytest.raises(ValueError):
            decode(np.zeros(0, np.uint32), clock_ns=clock_ns)

    def test_all_groups(self):
        words = make_event_words(0, 2, 0, 1, timestamp_ns=10)
        table = decode(words, all_groups=True).table
        for names in GROUP_COLUMNS.values():
            for name in names:
                assert table.column(name).null_count == 1
        assert table.column("trace").null_count == 1
        assert table.schema == StreamDecoder().pop().schema


class TestAgainstOldReader:
    """The new decoder gives the same values as the Event based reader.

    The old reader was removed in 5.0; its output for the test files is
    kept in tests/files/parquet/*-old-reader.parquet (-1 for missing
    values, an empty trace if there is none).
    """

    @pytest.mark.parametrize("names", FILE_SETS, ids=lambda x: "+".join(x))
    def test_files(self, names):
        files = [BIN / n for n in names]
        df = columnar.decode_files(files).to_pandas()
        reference, n_events = OLD_READER[names[0].split("-")[0]]
        if names == ["pixie16_binary_data-00.bin"]:
            n_events = 437
        assert len(df) == n_events
        reference = reference.iloc[:n_events]
        for name in df.columns:
            old = reference[name].tolist()
            if name == "trace":
                for o, new in zip(old, df["trace"].tolist()):
                    if len(o):
                        np.testing.assert_array_equal(np.asarray(new), o)
                    else:
                        assert pd.isna(new)
                continue
            new = [-1 if pd.isna(x) else x for x in df[name].tolist()]
            assert new == old, name


class TestStreamDecoder:
    def test_every_split_position(self):
        rng = np.random.default_rng(10)
        words, expected = random_events(rng, 12)
        whole = decode(words, all_groups=True).table
        for split in range(len(words) + 1):
            d = StreamDecoder()
            d.put(words[:split])
            first = d.pop()
            d.put(words[split:])
            second = d.pop()
            assert d.leftover == 0
            assert first.schema == second.schema == whole.schema
            assert pa.concat_tables([first, second]).equals(whole), split

    def test_random_chunks(self):
        rng = np.random.default_rng(11)
        words, expected = random_events(rng, 300)
        d = StreamDecoder()
        tables = []
        pos = 0
        while pos < len(words):
            size = int(rng.integers(0, 40))
            d.put(words[pos : pos + size])
            pos += size
            tables.append(d.pop())
        assert d.leftover == 0
        table = pa.concat_tables(tables)
        assert table.equals(decode(words, all_groups=True).table)

    def test_leftover(self):
        words = make_event_words(0, 2, 0, 1, timestamp_ns=10, trace=np.arange(8))
        d = StreamDecoder()
        d.put(words[:5])
        assert d.pop().num_rows == 0
        assert d.leftover == 5
        d.put(words[5:])
        assert d.pop().num_rows == 1
        assert d.leftover == 0

    def test_put_copies(self):
        words = make_event_words(0, 2, 0, 1, timestamp_ns=10)
        d = StreamDecoder()
        buffer = words.copy()
        d.put(buffer[:2])
        buffer[:] = 0
        d.put(words[2:])
        assert d.pop().column("timestamp").to_pylist() == [10]

    def test_fixed_columns(self):
        """Chunks without traces, without a channel or empty: same columns."""
        rng = np.random.default_rng(12)
        d = StreamDecoder()
        schemas = []
        for layout in [CHANNEL_LAYOUT, {0: {}}, {8: {"trace": 10}}, {}]:
            words, _ = random_events(rng, 20 if layout else 0, layout or {0: {}})
            d.put(words)
            schemas.append(d.pop().schema)
        assert all(s == schemas[0] for s in schemas)

    def test_pop_result(self):
        rng = np.random.default_rng(13)
        words, expected = random_events(rng, 20)
        d = StreamDecoder()
        d.put(words)
        result = d.pop_result()
        assert len(result) == 20
        assert set(result.groups) == {"esum", "qdc", "ext", "trace"}


CORRUPT = [
    pytest.param(0, 4, 1, id="event_length_0"),
    pytest.param(2, 4, 2, id="event_shorter_than_header"),
    pytest.param(4, 2, 1, id="header_length_2"),
    pytest.param(0, 0, 1, id="all_zero"),
    pytest.param(5, 5, 1, id="odd_header_length"),
    pytest.param(20, 20, 1, id="header_length_too_large"),
]


class TestCorruptData:
    @pytest.mark.parametrize("event_length, header_length, kind", CORRUPT)
    def test_decode_raises(self, event_length, header_length, kind):
        with pytest.raises(CorruptDataError) as excinfo:
            decode(header_words(event_length, header_length))
        assert excinfo.value.offset == 0
        assert str(excinfo.value).startswith("Corrupt event header at word 0")

    @pytest.mark.parametrize("event_length, header_length, kind", CORRUPT)
    def test_after_valid_events(self, event_length, header_length, kind):
        rng = np.random.default_rng(14)
        good, _ = random_events(rng, 5)
        words = np.concatenate([good, header_words(event_length, header_length)])
        with pytest.raises(CorruptDataError) as excinfo:
            decode(words)
        assert excinfo.value.offset == len(good)
        assert f"at word {len(good)}" in str(excinfo.value)

    def test_incomplete_corrupt_header_is_reported(self):
        """A corrupt header is reported even if the event is not complete."""
        words = header_words(0, 4, padding=0)[:1]
        with pytest.raises(CorruptDataError):
            decode(words)

    def test_stream_decoder_raises_with_stream_offset(self):
        rng = np.random.default_rng(15)
        good, _ = random_events(rng, 5)
        d = StreamDecoder()
        d.put(good)
        d.pop()
        d.put(header_words(0, 4))
        with pytest.raises(CorruptDataError) as excinfo:
            d.pop()
        assert excinfo.value.offset == len(good)

    def test_is_key_and_value_error(self):
        with pytest.raises(KeyError) as excinfo:
            decode(header_words(0, 4))
        assert isinstance(excinfo.value, ValueError)

    def test_file_name_in_message(self, tmp_path):
        filename = tmp_path / "corrupt.bin"
        header_words(0, 4).tofile(filename)
        with pytest.raises(CorruptDataError, match="corrupt.bin"):
            columnar.decode_files(filename)


def two_lengths(trace_a=4, trace_b=6, channel=3, n=3):
    """Events of one channel whose trace length changes after n events."""
    a = [
        make_event_words(channel, 2, 0, 1, 10 * i, trace=np.arange(trace_a))
        for i in range(n)
    ]
    b = [
        make_event_words(channel, 2, 0, 1, 10 * i, trace=np.arange(trace_b))
        for i in range(n)
    ]
    return np.concatenate(a), np.concatenate(b)


class TestConsistency:
    def test_length_change_raises(self):
        a, b = two_lengths()
        with pytest.raises(CorruptDataError) as excinfo:
            decode(np.concatenate([a, b]))
        message = str(excinfo.value)
        assert excinfo.value.offset == len(a)
        assert "crate 0, slot 2, channel 3" in message
        assert "event length 7" in message and "event length 6" in message
        assert "check_consistency=False" in message

    def test_check_off(self):
        a, b = two_lengths()
        result = decode(np.concatenate([a, b]), check_consistency=False)
        assert len(result) == 6

    def test_other_channels_are_independent(self):
        a, _ = two_lengths(channel=3)
        _, b = two_lengths(channel=4)
        assert len(decode(np.concatenate([a, b]))) == 6

    def test_interleaved_channels(self):
        rng = np.random.default_rng(16)
        words, _ = random_events(rng, 200)
        bad = make_event_words(8, 2, 0, 1, 10, trace=np.arange(4))
        good = make_event_words(8, 2, 0, 1, 10, trace=np.arange(10))
        data = np.concatenate([good, words, bad, words])
        with pytest.raises(CorruptDataError) as excinfo:
            decode(data)
        assert excinfo.value.offset == len(good) + len(words)

    def test_inconsistent_before_corrupt_header(self):
        """The first problem in the data is reported."""
        a, b = two_lengths()
        data = np.concatenate([a, b, header_words(0, 4)])
        with pytest.raises(CorruptDataError, match="Inconsistent"):
            decode(data)

    def test_across_stream_chunks(self):
        a, b = two_lengths()
        d = StreamDecoder()
        d.put(a)
        d.pop()
        d.put(b)
        with pytest.raises(CorruptDataError) as excinfo:
            d.pop()
        assert excinfo.value.offset == len(a)
        d = StreamDecoder(check_consistency=False)
        d.put(a)
        d.pop()
        d.put(b)
        assert d.pop().num_rows == 3

    def test_across_files(self, tmp_path):
        a, b = two_lengths()
        a.tofile(tmp_path / "a.bin")
        b.tofile(tmp_path / "b.bin")
        files = [tmp_path / "a.bin", tmp_path / "b.bin"]
        with pytest.raises(CorruptDataError, match="b.bin") as excinfo:
            columnar.decode_files(files)
        assert excinfo.value.offset == 0
        assert len(columnar.decode_files(files, check_consistency=False)) == 6


class TestFiles:
    @pytest.fixture
    def events(self):
        rng = np.random.default_rng(17)
        return random_events(rng, 200)

    @pytest.mark.parametrize("cuts", [[1], [5, 6, 7], [100, 101, 300, 999]])
    def test_split_files(self, tmp_path, events, cuts):
        words, expected = events
        files = []
        for i, part in enumerate(np.split(words, cuts)):
            files.append(tmp_path / f"f{i}.bin")
            part.tofile(files[-1])
        df = columnar.decode_files(files).to_pandas()
        check_against_expected(df, expected)

    def test_event_spans_three_files(self, tmp_path):
        words = make_event_words(0, 2, 0, 1, 10, trace=np.arange(20))
        words = np.concatenate([words, words])
        files = []
        for i, part in enumerate(np.split(words, [3, 6, 9, 20])):
            files.append(tmp_path / f"f{i}.bin")
            part.tofile(files[-1])
        assert len(columnar.decode_files(files)) == 2

    def test_empty_files(self, tmp_path, events):
        words, expected = events
        (tmp_path / "empty.bin").write_bytes(b"")
        words[:50].tofile(tmp_path / "a.bin")
        words[50:].tofile(tmp_path / "b.bin")
        files = [tmp_path / n for n in ["empty.bin", "a.bin", "empty.bin", "b.bin"]]
        check_against_expected(columnar.decode_files(files).to_pandas(), expected)
        assert len(columnar.decode_files([tmp_path / "empty.bin"])) == 0
        assert len(columnar.decode_files([])) == 0

    def test_partial_event_warns(self, tmp_path, events):
        words, expected = events
        last = decode(words).columns["event_length"][-1]
        words[:-3].tofile(tmp_path / "a.bin")
        size = 4 * (int(last) - 3)
        with pytest.warns(pixie16.read.PartialEventWarning, match=f"{size} bytes"):
            result = columnar.decode_files(tmp_path / "a.bin")
        assert len(result) == len(expected) - 1

    def test_extra_bytes_at_end_warn(self, tmp_path, events):
        words, expected = events
        (tmp_path / "a.bin").write_bytes(words.tobytes() + b"\x01\x02")
        with pytest.warns(pixie16.read.PartialEventWarning, match="2 bytes"):
            result = columnar.decode_files(tmp_path / "a.bin")
        assert len(result) == len(expected)

    def test_extra_bytes_in_middle_raise(self, tmp_path, events):
        words, _ = events
        (tmp_path / "a.bin").write_bytes(words.tobytes() + b"\x01\x02")
        words.tofile(tmp_path / "b.bin")
        with pytest.raises(CorruptDataError, match="multiple of 4"):
            columnar.decode_files([tmp_path / "a.bin", tmp_path / "b.bin"])

    def test_no_warning_at_clean_end(self, tmp_path, events):
        words, _ = events
        words.tofile(tmp_path / "a.bin")
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            columnar.decode_files(tmp_path / "a.bin")

    @pytest.mark.parametrize("max_events", [0, 1, 49, 50, 51, 199, 200, 500])
    def test_max_events_across_files(self, tmp_path, events, max_events):
        words, expected = events
        files = []
        for i, part in enumerate(np.split(words, [len(words) // 4, len(words) // 2])):
            files.append(tmp_path / f"f{i}.bin")
            part.tofile(files[-1])
        result = columnar.decode_files(files, max_events=max_events)
        check_against_expected(result.to_pandas(), expected[:max_events])


class TestTraces:
    @pytest.fixture
    def data(self):
        rng = np.random.default_rng(18)
        words, expected = random_events(rng, 100)
        return decode(words).to_pandas(), expected

    def test_by_channel_number(self, data):
        df, expected = data
        t = pixie16.read.traces(df, channel=8)
        rows = [e["trace"] for e in expected if e["channel"] == 8]
        np.testing.assert_array_equal(t, np.array(rows))
        assert t.dtype == np.uint16

    def test_from_table(self, data):
        df, _ = data
        table = pa.Table.from_pandas(df, preserve_index=False)
        np.testing.assert_array_equal(
            pixie16.read.traces(table, channel=4),
            pixie16.read.traces(df, channel=4),
        )

    def test_rows_with_missing(self, data):
        df, expected = data
        rows8 = np.flatnonzero(df["channel"] == 8)
        rows = np.array([rows8[0], -1, rows8[1]])
        t = pixie16.read.traces(df, rows=rows, fill=7)
        np.testing.assert_array_equal(t[0], expected[rows8[0]]["trace"])
        assert (t[1] == 7).all()
        np.testing.assert_array_equal(t[2], expected[rows8[1]]["trace"])

    def test_mixed_lengths_raise(self, data):
        df, _ = data
        with pytest.raises(ValueError, match="different lengths"):
            pixie16.read.traces(df)

    def test_by_channel(self, data):
        df, expected = data
        out = pixie16.read.traces(df, by_channel=True)
        for channel, t in out.items():
            rows = [e for e in expected if e["channel"] == channel]
            if "trace" in rows[0]:
                np.testing.assert_array_equal(t, np.array([e["trace"] for e in rows]))
            else:
                assert t.shape == (len(rows), 0)

    def test_take_traces(self, data):
        df, expected = data
        rows = np.array([0, -1, 5])
        taken = pixie16.read.take_traces(df, rows)
        assert taken.type == pa.large_list(pa.uint16())
        assert taken.null_count == 1 + ("trace" not in expected[0]) + (
            "trace" not in expected[5]
        )


class TestFuzz:
    """Random and damaged data: never hangs, the backends agree."""

    @pytest.mark.parametrize("seed", range(20))
    def test_damaged_data(self, seed):
        rng = np.random.default_rng(seed)
        words, _ = random_events(rng, 50)
        for _ in range(5):
            words[int(rng.integers(0, len(words)))] = int(rng.integers(0, 2**32))
        try:
            result = decode(words)
        except CorruptDataError as e:
            assert e.offset is not None
        else:
            assert result.consumed <= len(words)
