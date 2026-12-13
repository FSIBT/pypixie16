# Python 3.15+ imports these when they are first used (PEP 810); older
# versions ignore __lazy_modules__.
__lazy_modules__ = ["pixie16.read"]

from pathlib import Path

import numpy as np

from .. import task
from ...read import CorruptDataError, StreamDecoder

FILE_LIST = None
BATCH_SIZE: int = 50_000
BUFFER_SIZE: int = 1_000_000  # not used any more, kept for old configs
READ_WORDS: int = 4 * 1024 * 1024  # words decoded at a time (16 MB)


class LoadFiles(task.Task):
    """Load events from a list of list-mode files.

    The files are read as one continuous stream, in the given order, so
    events split across two files are joined (as in
    :func:`pixie16.read.decode_files`). Each item sent is a
    ``pyarrow.Table`` with at most ``batch_size`` rows and the fixed
    columns of :class:`pixie16.read.StreamDecoder`.

    Configuration: ``files``, ``batch_size`` (rows per table).
    ``buffer_size`` is accepted for old configurations and ignored.

    Reading is much faster than most analyses, so a chain that starts
    with LoadFiles keeps only a few tables waiting between two tasks
    (``HIGH_WATER_MARK``) instead of loading the whole run into memory.
    """

    HIGH_WATER_MARK = 4

    def do_init(self):
        """
        Initializes the task.

        Note:
            This method extends ``Task.do_init``.
        """

        self.config = {
            "files": FILE_LIST or (),
            "batch_size": BATCH_SIZE,
            "buffer_size": BUFFER_SIZE,
        }

        self.files = self.config["files"]
        self.batch_size = self.config["batch_size"]
        self.buffer_size = self.config["buffer_size"]
        self._reset()

    def _reset(self):
        self.decoder = None
        self.file_index = 0
        self.words = None  # memory map of the current file
        self.position = 0  # next word to read in the current file
        self.extra_bytes = 0  # bytes after the last full word of the last file
        self.table = None  # decoded rows not sent yet
        self.sent = 0  # rows of self.table already sent
        self.count = 0
        self.done = False

    def do_configure(self, config: dict):
        """
        Configures the task.

        Note:
            This method extends ``Task.do_configure``.
        """

        self.files = config.get("files", self.config["files"])
        self.batch_size = config.get("batch_size", self.config["batch_size"])
        self.buffer_size = config.get("buffer_size", self.config["buffer_size"])

    def do_start(self):
        """
        Starts the task.

        Note:
            This method extends ``Task.do_start``.
        """

        if not self.files:
            raise ValueError("LoadFiles requires a non-empty 'files' list")
        self._reset()
        self.files = [Path(f) for f in self.files]
        self.decoder = StreamDecoder()

    def _open_next_file(self) -> bool:
        """Memory map the next file; False if there is none."""
        self.words = None
        while self.file_index < len(self.files):
            filename = self.files[self.file_index]
            self.file_index += 1
            size = filename.stat().st_size
            last = self.file_index == len(self.files)
            if size % 4 and not last:
                raise CorruptDataError(
                    f"The size of {filename} is not a multiple of 4 bytes.", 0
                )
            if last:
                self.extra_bytes = size % 4
            if size // 4:
                self.words = np.memmap(
                    filename, dtype="<u4", mode="r", shape=(size // 4,)
                )
                self.position = 0
                return True
        return False

    def _decode_more(self) -> bool:
        """Decode the next piece of data; False at the end of the data."""
        while self.words is None or self.position >= len(self.words):
            if not self._open_next_file():
                return False
        end = min(self.position + READ_WORDS, len(self.words))
        self.decoder.put(self.words[self.position : end])
        self.position = end
        self.table = self.decoder.pop()
        self.sent = 0
        return True

    def do_work(self, datum: None):
        """
        Works for the task.

        Note:
            This method extends ``Task.do_work``.
        """

        if self.done:
            return None
        while self.table is None or self.sent >= len(self.table):
            if not self._decode_more():
                self._finish()
                return None

        out = self.table.slice(self.sent, self.batch_size)
        self.sent += len(out)
        self.count += len(out)
        self.report(
            {
                "count": self.count,
                "runtime": str(self.files[self.file_index - 1]),
            }
        )
        return out

    def _finish(self):
        leftover = 4 * self.decoder.leftover + self.extra_bytes
        if leftover:
            self.print(
                f"WARNING: {leftover} bytes at the end of the data do not form "
                "a complete event and were ignored."
            )
        self.words = None
        self.done = True
        self.send_finished()

    def do_stop(self):
        """
        Stops the task.

        Note:
            This method extends ``Task.do_stop``.
        """

        self.words = None

    def do_quit(self):
        """
        Quits the task.

        Note:
            This method extends ``Task.do_quit``.
        """

        self.words = None
