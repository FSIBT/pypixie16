from pathlib import Path

import pandas as pd
from pandas.testing import assert_frame_equal
import pytest

import pixie16


@pytest.fixture(scope="module")
def full_list_mode_binary_file():
    return (
        Path(__file__).parent.parent.parent
        / "files"
        / "bin"
        / "pixie16_binary_data-full.bin"
    )


@pytest.fixture(scope="module")
def split_list_mode_binary_files():
    files = [
        "pixie16_binary_data-00.bin",
        "pixie16_binary_data-01.bin",
        "pixie16_binary_data-02.bin",
        "pixie16_binary_data-03.bin",
        "pixie16_binary_data-04.bin",
    ]

    path = Path(__file__).parent.parent.parent / "files" / "bin"
    return [path / f for f in files]


@pytest.fixture(scope="module")
def split_list_mode_binary_files_out_of_order():
    files = [
        "pixie16_binary_data-00.bin",
        "pixie16_binary_data-02.bin",  # wrong order
        "pixie16_binary_data-01.bin",
        "pixie16_binary_data-03.bin",
        "pixie16_binary_data-04.bin",
    ]

    path = Path(__file__).parent.parent.parent / "files" / "bin"
    return [path / f for f in files]


@pytest.fixture(scope="module")
def list_mode_data_events():
    """Reference events written by the old reader (int64 columns, no nulls)."""
    path = Path(__file__).parent.parent.parent / "files" / "parquet"
    return pd.read_parquet(path / "pixie16-events.parquet")


def assert_matches_reference(read_events, reference):
    """Compare the columns both frames share, in the reader's dtypes.

    The data has header length 4, so the reader leaves out the energy-sum
    columns that the old reader filled with zeros, and the trace column.
    """
    columns = [c for c in read_events.columns if c in reference.columns]
    assert columns == [
        "channel",
        "crate",
        "slot",
        "timestamp",
        "CFD_fraction",
        "energy",
        "CFD_error",
        "pileup",
        "trace_flag",
    ]
    expected = reference[columns].astype(read_events.dtypes[columns].to_dict())
    assert_frame_equal(read_events[columns], expected)
    for column in ["Esum_trailing", "Esum_leading", "Esum_gap", "baseline"]:
        assert (reference[column] == 0).all()
    assert all(len(t) == 0 for t in reference["trace"])


@pytest.fixture(scope="module")
def split_all_binary_file():
    return Path(__file__).parent.parent.parent / "files" / "bin" / "split-all.bin"


@pytest.fixture(scope="module")
def split_binary_files_with_energy_sums_and_traces():
    path = Path(__file__).parent.parent.parent / "files" / "bin"
    return [path / "split-01.bin", path / "split-02.bin"]


class TestReadListModeData:
    def test_read_full_binary_file(
        self, full_list_mode_binary_file, list_mode_data_events
    ):
        read_events = pixie16.read.read_list_mode_data([full_list_mode_binary_file])
        assert_matches_reference(read_events, list_mode_data_events)

    def test_read_split_binary_file(
        self, split_list_mode_binary_files, list_mode_data_events
    ):
        read_events = pixie16.read.read_list_mode_data(split_list_mode_binary_files)
        assert len(read_events) > 0
        assert_matches_reference(read_events, list_mode_data_events)

    def test_read_split_binary_file_out_of_order(
        self, split_list_mode_binary_files_out_of_order
    ):
        with pytest.raises(KeyError) as excinfo:
            pixie16.read.read_list_mode_data(split_list_mode_binary_files_out_of_order)
        message = str(excinfo.value)
        assert "not in the same order" in message
        assert "pixie16_binary_data-02.bin" in message

    def test_max_events(self, full_list_mode_binary_file):
        full = pixie16.read.read_list_mode_data(full_list_mode_binary_file)
        first = pixie16.read.read_list_mode_data(
            full_list_mode_binary_file, max_events=10
        )
        assert len(first) == 10
        assert_frame_equal(first, full.iloc[:10])

    def test_read_split_with_energy_sums_and_traces(
        self,
        split_binary_files_with_energy_sums_and_traces,
        split_all_binary_file,
    ):
        """[split-01.bin, split-02.bin] must equal [split-all.bin].

        Exercises header_length=8 (energy sums), trace decoding, and
        cross-file event stitching (the 6th event spans the file boundary).
        """
        from pandas.testing import assert_frame_equal

        split_result = pixie16.read.read_list_mode_data(
            split_binary_files_with_energy_sums_and_traces
        )
        all_result = pixie16.read.read_list_mode_data([split_all_binary_file])

        assert len(split_result) == len(all_result)
        assert_frame_equal(
            split_result.reset_index(drop=True), all_result.reset_index(drop=True)
        )


class TestAPICoverage:
    """Smoke tests for functions that previously had no test coverage."""

    def test_timestamps_and_sizes_from_files_generator(
        self, full_list_mode_binary_file
    ):
        pairs = list(
            pixie16.read.timestamps_and_sizes_from_files_generator(
                [full_list_mode_binary_file]
            )
        )
        assert len(pairs) > 0
        timestamps, sizes = zip(*pairs)
        # All timestamps should be non-negative
        assert all(t >= 0 for t in timestamps)
        # All event sizes should be positive words
        assert all(s > 0 for s in sizes)
        # Timestamps from pixie16_binary_data-full.bin have header_length=4 events
        assert all(s >= 4 for s in sizes)

    def test_timestamps_and_sizes_matches_event_count(self, full_list_mode_binary_file):
        n_events_df = len(
            pixie16.read.read_list_mode_data([full_list_mode_binary_file])
        )
        n_pairs = sum(
            1
            for _ in pixie16.read.timestamps_and_sizes_from_files_generator(
                [full_list_mode_binary_file]
            )
        )
        assert n_pairs == n_events_df


class TestEmptyFiles:
    @pytest.fixture
    def empty_file(self, tmp_path):
        filename = tmp_path / "empty.bin"
        filename.write_bytes(b"")
        return filename

    def test_empty_files_are_skipped(
        self, empty_file, split_list_mode_binary_files, full_list_mode_binary_file
    ):
        files = list(split_list_mode_binary_files)
        files = [empty_file, *files[:2], empty_file, *files[2:], empty_file]
        assert_frame_equal(
            pixie16.read.read_list_mode_data(files),
            pixie16.read.read_list_mode_data(full_list_mode_binary_file),
        )

    def test_only_empty_files(self, empty_file):
        assert len(pixie16.read.read_list_mode_data([empty_file, empty_file])) == 0
        assert pixie16.read.data_rate_from_file(empty_file) == {}
