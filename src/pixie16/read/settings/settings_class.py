"""The main implementation of the Settings class."""

# Python 3.15+ imports these when they are first used (PEP 810); older
# versions ignore __lazy_modules__.
__lazy_modules__ = ["pandas"]

from collections import UserDict, UserList
import copy
import json
from pathlib import Path
import struct
from typing import Union

import pandas as pd

from .units import SETTINGS_UNITS_TBL
from .file_format import SETTINGS_FILE_FORMAT
from .field_classes import (
    Entity,
    ABField,
    BinaryField,
    OffsetVoltageField,
    TraceDelayField,
)
from .old_settings_class import read_old_settings

# the names `from settings_class import *` exports. Without a list it
# would also export the modules imported above, and pandas would be
# imported (exporting a lazy import imports it)
__all__ = [
    "SETTINGS_UNITS_TBL",
    "SETTINGS_FILE_FORMAT",
    "Entity",
    "ABField",
    "BinaryField",
    "OffsetVoltageField",
    "TraceDelayField",
    "read_old_settings",
    "load_settings",
    "load_stats",
    "SettingsBase",
    "Settings",
    "Stats",
    "CrateSettings",
]


def load_settings(file, module=0):
    """Takes the name of a settings file and the index of the module of interest. Returns a Settings object."""
    return Settings.from_file(file, module)


def load_stats(file, module=0):
    """Takes the name of a settings file and the index of the module of interest. Returns a Settings object."""
    return Stats.from_file(file, module)


class SettingsBase(UserDict):
    """A 1:1 mapping of the settings file to a dictionary.

    We also provide some helper methods to more easily access the values.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.data_raw = {}
        self.index = {}
        self.index_raw = {}
        self.duplicate_keys = []
        self._duplicate_paths = {}
        self.filename = None  # only set by from_file

    def create_index(self, d: dict = None, level: list = None):
        """Create an index.

        We use the index later to be able to look up

        self["channel"]["input"]["VetoStretch"]
        by just using
        self.get_by_name("VetoStretch")

        At the same time, we keep track of leaf names that occur at more
        than one place (e.g. "rev" or "version" in the metadata of every
        firmware file), so that get_by_name/set_by_name can refuse them
        instead of silently picking one.

        Returns a dictionary mapping each leaf name to a list of all the
        paths (lists of keys) where it occurs. The index of the object is
        only updated when called without arguments.
        """

        top_level = d is None
        if top_level:
            d = self.data
        if level is None:
            level = []

        paths = {}

        for k, v in d.items():
            if isinstance(v, dict):
                for nk, nv in self.create_index(v, [*level, k]).items():
                    paths.setdefault(nk, []).extend(nv)
            else:
                paths.setdefault(k, []).append(level.copy())

        if top_level:
            self.index = {k: v[-1] for k, v in paths.items()}
            self.duplicate_keys = sorted(k for k, v in paths.items() if len(v) > 1)
            self._duplicate_paths = {k: paths[k] for k in self.duplicate_keys}

        return paths

    def _lookup_level(self, name: str) -> list:
        """Return the path to a unique leaf name, raise KeyError otherwise."""
        if name in self.duplicate_keys:
            locations = ", ".join(
                "/".join([*p, name]) for p in self._duplicate_paths[name]
            )
            raise KeyError(
                f"'{name}' is ambiguous, it exists at {locations}; "
                "access it via the full path instead"
            )
        return self.index[name]

    def transform(self, data):
        """Function that can be used to transform data.

        Used for Settings where the data stores is not in the same
        format as the data in the settings files, e.g. settings names
        are different and values are different.  For examples, we have
        names and values for certain bits.
        """
        return data

    # which entry of `read_old_settings` holds the data for this class
    # when reading an old binary .set file: 0 = settings, 1 = stats
    _set_file_entry = 0

    @classmethod
    def from_file(cls, file: Path | str, module: int = 0):
        """Creates a Settings object from a .json or an old binary .set file.

        A .set file is converted in memory, no .json file is written
        (use `convert_old_settings` for that).
        """

        if isinstance(file, str):
            file = Path(file)

        if file.suffix == ".json":
            with file.open("r") as fp:
                data = json.load(fp)[module]
        elif file.suffix == ".set":
            data = read_old_settings(file, [module])[cls._set_file_entry][0]
        else:
            raise ValueError(
                f"Unknown file type for settings file {file} (should be .json or .set)"
            )

        setting = cls()
        setting.data_raw = copy.deepcopy(data)
        setting.data = setting.transform(data)
        setting.create_index()
        setting.filename = file
        return setting

    @classmethod
    def from_dict(cls, data: dict):
        """Creates a Settings object from a file."""
        setting = cls()
        setting.data_raw = copy.deepcopy(data)
        # transform works in place, so don't modify the caller's dict
        setting.data = setting.transform(copy.deepcopy(data))
        setting.create_index()
        return setting

    def get_by_name(self, name: str):
        """Alternative way to access keys in the dictionary.

        The advantage of using `get` is that it will look at all
        levels inside the setting dict and return the value. This only
        works if the key is unique. Otherwise, we raise an exception.
        """
        level = self._lookup_level(name)
        d = self
        for l in level:
            d = d[l]
        return d[name]

    def set_by_name(self, name: str, value) -> None:
        """Alternative way to access keys in the dictionary.

        The advantage of using `set` is that it will look at all
        levels inside the setting dict and set the correct value. This only
        works if the key is unique. Otherwise, we raise an exception.
        """
        level = self._lookup_level(name)
        d = self
        for l in level:
            d = d[l]
        d[name] = value


class Settings(SettingsBase):
    """Data from a settings json file.

    We also convert certain values from u32 into readable values, e.g.
    OffsetDAC into Volts.

    """

    def apply_func(self, data, name, func):
        """Apply a function to a certain value. Leaves the name untouched."""
        keys = name.split("/")
        name = keys[-1]
        keys = keys[:-1]
        tmp = data
        for k in keys:
            tmp = tmp[k]

        if isinstance(tmp[name], list):
            tmp[name] = [func(x) for x in tmp[name]]
        else:
            tmp[name] = func(tmp[name])
        return data

    def transform_offset(self, value):
        """See Prog Manual Version 3.07, page 97."""
        return 1.5 * ((int(value) - 32768) / 32768)

    def inverse_transform_offset(self, value):
        """The DAC value (16 bit) for an offset in Volts."""
        return min(max(round(value / 1.5 * 32768 + 32768), 0), 65535)

    def transform(self, data):
        data = self.apply_func(data, "channel/input/OffsetDAC", self.transform_offset)
        return data

    def to_raw(self) -> dict:
        """The settings as they are in a settings file of XIA's library.

        This undoes `transform`, so the result can be written to a file
        that is loaded into the pixie16. The object is not changed.
        """
        return self.apply_func(
            copy.deepcopy(self.data),
            "channel/input/OffsetDAC",
            self.inverse_transform_offset,
        )


class Stats(SettingsBase):
    _set_file_entry = 1

    def to_pandas(self):
        df = pd.DataFrame(self.data)
        df["channel"] = list(range(16))
        return df


class CrateSettings(UserList):
    def __init__(self, input=None):
        if input is None:
            self.data = []
        else:
            self.data = list(input)
            for x in self.data:
                assert isinstance(x, Settings), (
                    "Can only put Seetings in CrateSettings."
                )
