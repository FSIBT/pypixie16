# Python 3.15+ imports these when they are first used (PEP 810), so code
# that only needs the settings (e.g. pixie16.control) does not load the
# list-mode decoder and pyarrow. Older versions ignore __lazy_modules__.
# A star import cannot be lazy, so the names are listed.
__lazy_modules__ = [
    "pixie16.read.list_mode",
    "pixie16.read.list_mode.columnar",
    "pixie16.read.list_mode.errors",
]

import pixie16.read.list_mode as list_mode

# the submodules, which the star import of list_mode used to export
import pixie16.read.list_mode.columnar as columnar
import pixie16.read.list_mode.errors as errors
from pixie16.read.list_mode.columnar import (
    BACKEND,
    CorruptDataError,
    DecodeResult,
    PartialEventWarning,
    StreamDecoder,
    data_rate_from_file,
    data_rate_per_channel_from_file,
    decode,
    decode_files,
    read_list_mode_data,
    take_traces,
    timestamps_and_sizes_from_files_generator,
    timestamps_sizes_and_channel_from_files_generator,
    traces,
)
from .settings import *
