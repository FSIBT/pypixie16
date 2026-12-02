"""Small helper functions that are used in several places."""

import math
import re

_UNITS = {"h": 3600, "m": 60, "s": 1}
_PART = re.compile(r"(\d+(?:\.\d*)?|\.\d+)\s*([hms])", re.IGNORECASE)


def parse_runtime(time_string: str | int | float | None) -> int:
    """Parse a duration like ``"1m"``, ``"1h30m"``, ``"90m"`` or ``"25s"``.

    A plain number (``"300"``, ``"2.5"`` or a number) is taken as seconds.
    Units are ``h``, ``m`` and ``s``; they can be combined (``"1h 5m 10s"``)
    and have decimals (``"1.5h"``). An empty string or None gives 0.

    Returns:
        The duration in seconds, rounded to an integer.

    Raises:
        ValueError: if the string cannot be parsed or the duration is
            negative.
    """
    if time_string is None:
        return 0
    if isinstance(time_string, int | float):
        seconds = float(time_string)
    else:
        text = time_string.strip()
        if not text:
            return 0
        try:
            seconds = float(text)
        except ValueError:
            parts = _PART.findall(text)
            if not parts or _PART.sub("", text).strip():
                raise ValueError(
                    f"Cannot parse duration {time_string!r}; use e.g. "
                    "300, 25s, 5m, 1.5h or 1h30m"
                ) from None
            seconds = sum(float(value) * _UNITS[unit.lower()] for value, unit in parts)
    if not math.isfinite(seconds):
        raise ValueError(f"Duration {time_string!r} is not a finite number")
    if seconds < 0:
        raise ValueError(f"Duration {time_string!r} is negative")
    return round(seconds)
