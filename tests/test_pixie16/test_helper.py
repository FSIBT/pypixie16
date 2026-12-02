import pytest

from pixie16.helper import parse_runtime


@pytest.mark.parametrize(
    "text, seconds",
    [
        ("1m", 60),
        ("90m", 5400),
        ("1h", 3600),
        ("1.5h", 5400),
        ("1h30m", 5400),
        ("1h 5m 10s", 3910),
        ("25s", 25),
        ("25S", 25),
        ("300", 300),
        ("5.5", 6),
        (" 2m ", 120),
        ("", 0),
        (None, 0),
        (42, 42),
        (2.4, 2),
    ],
)
def test_parse_runtime(text, seconds):
    assert parse_runtime(text) == seconds


@pytest.mark.parametrize(
    "text", ["abc", "1x", "1m foo", "m", "-5", "1h-5m", "inf", "nan", float("inf")]
)
def test_parse_runtime_rejects(text):
    with pytest.raises(ValueError):
        parse_runtime(text)
