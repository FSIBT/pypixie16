"""Input limits of the scope (XIA PixieSDK hw::limit and channel.cpp)."""

import pytest

from pixie16.ui.scope.parameter_validation import PixieParameterValidator


@pytest.fixture
def validator():
    return PixieParameterValidator("500MHz")


def valid(validator, name, value):
    return validator.validate_parameter(name, value)[0]


@pytest.mark.parametrize("sfr", [1, 2, 3, 6])
def test_energy_filter_limits_follow_slow_filter_range(validator, sfr):
    validator.set_filter_context(slow_filter_range=sfr)
    step = 2**sfr / 100  # µs per decimated step
    rise = validator.get_parameter_info("ENERGY_RISETIME")
    flat = validator.get_parameter_info("ENERGY_FLATTOP")
    # SlowLength >= 2, SlowGap >= 3, SlowLength + SlowGap <= 127
    assert (rise.min_value, rise.max_value) == pytest.approx((2 * step, 124 * step))
    assert (flat.min_value, flat.max_value) == pytest.approx((3 * step, 125 * step))
    assert valid(validator, "ENERGY_RISETIME", 124 * step)
    assert not valid(validator, "ENERGY_RISETIME", 125 * step)


def test_cfd_limits(validator):
    assert valid(validator, "CFDScale", 7)
    assert not valid(validator, "CFDScale", 8)
    assert not valid(validator, "CFDThresh", 0)
    assert valid(validator, "CFDThresh", 1)
    assert not valid(validator, "CFDDelay", 0.0)
    assert valid(validator, "CFDDelay", 0.01)
    assert valid(validator, "CFDDelay", 0.63)
    assert not valid(validator, "CFDDelay", 0.64)


@pytest.mark.parametrize("fast_length", [2, 10, 127])
def test_trigger_threshold_fits_fast_thresh(validator, fast_length):
    validator.set_filter_context(fast_length=fast_length)
    maximum = validator.get_parameter_info("TRIGGER_THRESHOLD").max_value
    # FastThresh = TRIGGER_THRESHOLD * FastLength * 5 is 16 bits, and the
    # SDK changes values from FAST_THRESHOLD_MAX = 65535 on
    assert maximum * fast_length * 5 < 65535
    assert (maximum + 1) * fast_length * 5 >= 65535
    assert valid(validator, "TRIGGER_THRESHOLD", maximum)
    assert not valid(validator, "TRIGGER_THRESHOLD", maximum + 1)
