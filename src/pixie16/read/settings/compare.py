import itertools
import re

import numpy as np
from rich import print


from .settings_class import Settings


class _Missing:
    """Marker for a key or list entry that only exists in one of the settings."""

    def __repr__(self):
        return "<missing>"


MISSING = _Missing()


def compare_dict(A, B, key_string):
    """Deep ompare two dictionarys.

    Return a list of key and values that are different, e.g.
    [...,
     ["a/b/c/", valueA, valueB],
     ...
    ]

    """
    all_keys = set(A.keys()) | set(B.keys())

    output = []

    for key in all_keys:
        new_key_string = f"{key_string}/{key}"
        output += _compare_values(
            A.get(key, MISSING), B.get(key, MISSING), new_key_string
        )
    return output


def compare_list(A, B, key_string):
    """Deep ompare two lists.

    Return a list of key and values that are different, e.g.
    [...,
     ["a/b/c/", valueA, valueB],
     ...
    ]

    """

    output = []

    for i, (valueA, valueB) in enumerate(
        itertools.zip_longest(A, B, fillvalue=MISSING)
    ):
        output += _compare_values(valueA, valueB, f"{key_string}[{i}]")
    return output


def _compare_values(valueA, valueB, key_string):
    """Compare two values, recursing into dicts and lists.

    Values that only exist on one side (MISSING) or have different
    types are reported as differences.
    """
    if isinstance(valueA, dict) and isinstance(valueB, dict):
        return compare_dict(valueA, valueB, key_string)
    if isinstance(valueA, list) and isinstance(valueB, list):
        return compare_list(valueA, valueB, key_string)
    if valueA == valueB:
        return []
    return [[key_string, valueA, valueB]]


_CHANNEL_KEY = re.compile(r"^/channel/.*?\[(\d+)\]")


def _show_key(key, channels):
    """Channel settings are only shown for the selected channels, all others always."""
    match = _CHANNEL_KEY.match(key)
    if match is None:
        return True
    return int(match.group(1)) in channels


def _name(setting):
    filename = getattr(setting, "filename", None)
    return filename.name if filename is not None else "(not read from a file)"


def compare_module_setting(A, B, quiet=False, channels=None, raw=False):
    """Compare the settings of two modules (for the new json based settings)

    Print the difference.

    If quiet is True, then just return True/False depending if they differ or not.

    The functions assumes that both settings have the same structure.
    """

    if not isinstance(A, Settings):
        print(
            "[red]ERROR[/] compare_module_setting: The first Setting is not a Settings object."
        )
        return None

    if not isinstance(B, Settings):
        print(
            "[red]ERROR[/] compare_module_setting: The second Setting is not a Settings object."
        )
        return None

    if raw:
        output = compare_dict(A.data_raw, B.data_raw, "")
    else:
        output = compare_dict(A.data, B.data, "")

    if channels is None:
        channels = list(range(16))

    if not quiet:
        print("Comparing settings:")
        print(f"  a: {_name(A)}")
        print(f"  b: {_name(B)}")
        print("")
        if output:
            keylen = max(len(k[0]) for k in output)
            print(f"{'settting':<{keylen}} {'a':>10} {'b':>10}")
            for key, val_a, val_b in sorted(output, key=lambda x: x[0]):
                if _show_key(key, channels):
                    print(f"{key:<{keylen}} {val_a!s:>10} {val_b!s:>10}")
        else:
            print("Settings are identical")

    else:
        return len(output) > 0
