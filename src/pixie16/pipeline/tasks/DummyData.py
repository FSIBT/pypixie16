import time
from importlib.resources import files

import numpy as np

from .. import task


PAUSE: float = 0.2
DEFAULT_MODULES: list[int] = [2]
DEFAULT_RUNTIME: int = 2
DEFAULT_CHUNK_SIZE: int = 20_000  # 32-bit words per chunk

# a short list-mode recording (module in slot 2, channels 9 and 10)
DATA_FILE = "dummy-list-mode-data.bin"


class DummyData(task.Task):
    """
    Sends recorded list-mode data into the pipeline, as if it came from
    the pixie16.

    Like ``control.read_list_mode_fifo``, every item it sends is a list
    with one array of 32-bit words per module. The chunks are cut at
    fixed sizes, so events are split between chunks, as they are when
    reading the FIFO. The recording is repeated until ``runtime``
    seconds have passed; then the task sends FINISHED.

    Configuration: ``modules`` (list of slots), ``runtime`` (s) and
    ``chunk_size`` (words per chunk).
    """

    def do_init(self):
        """
        Initialzies the task.

        Note:
            This method extends ``Task.do_init``.
        """

        with (files("pixie16") / "data" / DATA_FILE).open("rb") as f:
            self.data = np.frombuffer(f.read(), dtype="<u4")

        self.config = {
            "modules": DEFAULT_MODULES,
            "runtime": DEFAULT_RUNTIME,
            "chunk_size": DEFAULT_CHUNK_SIZE,
        }

        # Set default values directly as attributes
        self.modules = DEFAULT_MODULES
        self.runtime = DEFAULT_RUNTIME
        self.chunk_size = DEFAULT_CHUNK_SIZE
        self.position = 0
        self.time_start = time.time()

    def do_configure(self, config: dict):
        """
        Configures the task.

        Note:
            This method extends ``Task.do_configure``.
        """

        self.modules = config.get("modules", self.config["modules"])
        self.runtime = config.get("runtime", self.config["runtime"])
        self.chunk_size = config.get("chunk_size", self.config["chunk_size"])

    def do_start(self):
        """
        Starts the task.

        Note:
            This method extends ``Task.do_start``.
        """

        self.position = 0
        self.time_start = time.time()

    def do_work(self, datum: None):
        """
        Works for the task.

        Note:
            This method extends ``Task.do_work``.
        """

        # Checking runtime.
        if time.time() - self.time_start >= self.runtime:
            self.send_finished()
            return None

        time.sleep(PAUSE)

        # Chuncking dummy data.
        binary = self.data[self.position : self.position + self.chunk_size]
        self.position += self.chunk_size
        if self.position >= len(self.data):
            self.position = 0

        return [binary.copy() for _ in self.modules]
