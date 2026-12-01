import numpy as np
from numpy.testing import assert_array_equal

from pixie16.read.mca import read_mca_mode_data


def test_read_mca_mode_data(tmp_path):
    """16 channels of 32k little-endian uint32 bins are read back unchanged."""
    data = np.arange(16 * 32 * 1024, dtype="<u4")
    filename = tmp_path / "mca.bin"
    data.tofile(filename)

    result = read_mca_mode_data(filename)

    assert sorted(result) == list(range(16))
    for channel, spectrum in result.items():
        assert isinstance(spectrum, np.ndarray)
        assert_array_equal(
            spectrum, data[channel * 32 * 1024 : (channel + 1) * 32 * 1024]
        )
