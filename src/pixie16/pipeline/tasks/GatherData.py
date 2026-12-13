import pathlib

from .. import task
import datetime
from collections import defaultdict
import numpy as np


class GatherData(task.Task):
    """
    Creates larger data buckets out of the data directly from the FPGA.

    It has two buckets for (1) sending data to the next queue and (2) saving
    data to disk.
    """

    def save_data(self, out):
        timestamp = datetime.datetime.today().strftime("%Y-%m-%d-%H-%M-%S")
        for k, v in out.items():
            file = self.path / f"data-mod{k}-{timestamp}-{self.file_counter:05d}.bin"
            v.tofile(str(file))
        self.file_counter += 1

    @staticmethod
    def _nbytes(element) -> int:
        """Size of one piece of data in bytes (8 for scalars)."""
        if hasattr(element, "nbytes"):
            return element.nbytes
        if np.isscalar(element):
            return 8
        try:
            return len(element) * 8  # estimate
        except TypeError:
            return 8

    def get_size(self, data):
        """Largest number of bytes buffered for one module in data."""
        if data is self.data_queue:
            sizes = self.queue_bytes
        elif data is self.data_disk:
            sizes = self.disk_bytes
        else:
            sizes = {k: sum(map(self._nbytes, v)) for k, v in data.items()}
        return max(sizes.values(), default=0)

    def _reset_queue(self):
        self.data_queue = defaultdict(list)
        # bytes in data_queue per module, so that the size does not have
        # to be summed over all pieces for each new piece
        self.queue_bytes = defaultdict(int)

    def _reset_disk(self):
        self.data_disk = defaultdict(list)
        self.disk_bytes = defaultdict(int)

    def do_init(self):
        """
        Initialzies the task.

        Note:
            This method extends ``Task.do_init``.
        """

        self.mycounter = 0
        self.file_counter = 0

        # Initialize data structures here instead of in do_configure
        self._reset_queue()
        self._reset_disk()

        self.config = {
            "binary_save_size": 50e6,  # file size
            "binary_size": 5e6,  # to next Task
            "binary_save_path": pathlib.Path("."),
            "binary_save_data": True,
        }
        self.path = pathlib.Path(self.config.get("binary_save_path", "."))

    def do_configure(self, config: dict):
        """
        Configures the task.

        Note:
            This method extends ``Task.do_configure``.
        """

        # Getting configuration fields.
        self.binary_save_size = config.get(
            "binary_save_size", self.config["binary_save_size"]
        )
        self.binary_size = config.get("binary_size", self.config["binary_size"])
        self.binary_save_path = config.get(
            "binary_save_path", self.config["binary_save_path"]
        )
        self.binary_save_data = config.get(
            "binary_save_data", self.config["binary_save_data"]
        )
        # only change the path if a new one is given (subclasses may set
        # self.path themselves)
        if "binary_save_path" in config:
            self.path = pathlib.Path(config["binary_save_path"])

        # Only reset data structures if explicitly requested
        if config.get("reset_data_structures", False):
            self._reset_queue()
            self._reset_disk()

    def do_work(self, value):
        """
        Works for the task.

        Note:
            This method extends ``Task.do_work``.
        """

        self.mycounter += 1

        # a list with one array per module (from read_list_mode_fifo) or
        # a dict {module: array}
        items = value.items() if isinstance(value, dict) else enumerate(value)
        for i, data in items:
            size = self._nbytes(data)
            self.data_queue[i].append(data)
            self.queue_bytes[i] += size
            self.data_disk[i].append(data)
            self.disk_bytes[i] += size

        # handle data for saving
        data_size = self.get_size(self.data_disk)
        data_save_size = data_size
        if data_size:
            if data_size > self.config["binary_save_size"]:
                out = {
                    k: self.safe_concatenate(v) for k, v in self.data_disk.items() if v
                }
                if self.config["binary_save_data"]:
                    self.save_data(out)
                self._reset_disk()

        # handle data for queue
        data_size = self.get_size(self.data_queue)
        if not data_size:
            return

        self.send_report({"data_size": data_size, "data_save_size": data_save_size})
        if data_size > self.config.get("binary_size"):
            out = {k: self.safe_concatenate(v) for k, v in self.data_queue.items() if v}
            self._reset_queue()
            return out

    def do_stop(self):
        """
        Stops the task.

        Note:
            This method extends ``Task.do_stop``.
        """

        out_queue = {
            k: self.safe_concatenate(v) for k, v in self.data_queue.items() if v
        }
        out_disk = {k: self.safe_concatenate(v) for k, v in self.data_disk.items() if v}
        if not self._is_final:
            self.send_data(out_queue)
        if out_disk:
            if self.config["binary_save_data"]:
                self.save_data(out_disk)
        self._reset_queue()
        self._reset_disk()
        self.send_report({"data_size": 0, "data_save_size": 0})

    def safe_concatenate(self, arrays):  # Add 'self' parameter
        """Safely concatenate arrays, handling zero-dimensional arrays."""
        if not arrays:
            return np.array([])

        safe_arrays = []
        for arr in arrays:
            if np.isscalar(arr):
                safe_arrays.append(np.array([arr]))
            elif isinstance(arr, np.ndarray) and arr.ndim == 0:
                safe_arrays.append(np.array([arr.item()]))
            else:
                safe_arrays.append(arr)

        return np.concatenate(safe_arrays)
