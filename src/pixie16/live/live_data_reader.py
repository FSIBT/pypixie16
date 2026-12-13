"""
Live data reader for real-time Pixie16 data processing.
"""

import time
import threading
from collections.abc import Callable

import numpy as np
import pyarrow as pa

from ..read import CorruptDataError, StreamDecoder


class LiveDataReader:
    """Decode list-mode data in a worker thread as it arrives.

    Data is added with :meth:`add_data` (from any thread). The worker
    thread decodes the complete events and calls the table callbacks
    with a pyarrow.Table of the new events (the columns of
    :class:`pixie16.read.StreamDecoder`).
    """

    def __init__(self, clock_ns: int = 10, check_consistency: bool = True):
        self.decoder = StreamDecoder(clock_ns, check_consistency)
        # add_data and the worker thread both use the decoder
        self.decoder_lock = threading.Lock()
        self._new_data = False  # data was added since the last decode

        # Threading and control
        self.processing_thread = None
        self.is_running = False
        self.stop_event = threading.Event()

        # Statistics and monitoring
        self.stats = {
            "events_processed": 0,
            "bytes_processed": 0,
            "processing_rate": 0.0,
            "start_time": None,
            "last_update": time.time(),
        }

        # Table callbacks (the scope uses one), called from the worker thread
        self.table_callbacks = []

        # Error callbacks: called from the worker thread with a message when
        # processing stops because of an error
        self.error_callbacks = []
        # Message of the error that stopped processing (None if no error)
        self.error = None

    def add_table_callback(self, callback: Callable[[pa.Table], None]):
        self.table_callbacks.append(callback)

    def add_error_callback(self, callback: Callable[[str], None]):
        self.error_callbacks.append(callback)

    def start_processing(self):
        if self.is_running:
            return

        self.is_running = True
        self.stop_event.clear()
        self.stats["start_time"] = time.time()

        self.processing_thread = threading.Thread(
            target=self._processing_loop, daemon=True
        )
        self.processing_thread.start()
        print("Live data processing started")

    def stop_processing(self):
        if not self.is_running:
            return

        self.is_running = False
        self.stop_event.set()

        if self.processing_thread:
            self.processing_thread.join(timeout=2.0)

        print("Live data processing stopped")

    def add_data(self, data: np.ndarray):
        # After an error nothing reads the buffer any more; storing more
        # data would only grow it without bound.
        if self.error is not None:
            return

        if data.dtype != np.uint32:
            data = data.view(np.uint32)

        with self.decoder_lock:
            self.decoder.put(data)
            self._new_data = True
        self.stats["bytes_processed"] += len(data) * 4

    def get_statistics(self) -> dict[str, any]:
        stats = self.stats.copy()

        if stats["start_time"]:
            stats["uptime"] = time.time() - stats["start_time"]

        # words waiting to be decoded or held back as an incomplete event
        with self.decoder_lock:
            stats["buffer_size"] = self.decoder.leftover
        stats["is_running"] = self.is_running

        return stats

    def _processing_loop(self):
        last_stats_update = time.time()
        events_since_last_update = 0

        while not self.stop_event.wait(0.001):
            try:
                table = None
                with self.decoder_lock:
                    if self._new_data:
                        table = self.decoder.pop()
                        self._new_data = False
                if table is not None and table.num_rows:
                    events_since_last_update += table.num_rows
                    for callback in self.table_callbacks:
                        try:
                            callback(table)
                        except Exception as e:
                            print(f"Error in table callback: {e}")

                current_time = time.time()
                if current_time - last_stats_update >= 1.0:
                    time_elapsed = current_time - last_stats_update
                    self.stats["processing_rate"] = (
                        events_since_last_update / time_elapsed
                    )
                    self.stats["events_processed"] += events_since_last_update
                    self.stats["last_update"] = current_time

                    events_since_last_update = 0
                    last_stats_update = current_time

            except CorruptDataError as e:
                # the stream cannot be resynchronised, so stop processing
                self._fail(f"Corrupt data in stream, stopping live processing: {e}")
                break
            except Exception as e:
                self._fail(f"Error in live data processing: {e}")
                break

    def _fail(self, message: str):
        """Stop accepting data and report the error to the error callbacks."""
        print(message)
        self.error = message
        self.is_running = False
        for callback in self.error_callbacks:
            try:
                callback(message)
            except Exception as e:
                print(f"Error in error callback: {e}")


class LiveDataSourceInterface:
    def __init__(self, live_reader: LiveDataReader):
        self.live_reader = live_reader
        self.is_active = False
        self.simulation_thread = None

    def start_acquisition(self):
        self.is_active = True
        self.live_reader.start_processing()

    def stop_acquisition(self):
        self.is_active = False
        self.live_reader.stop_processing()

        if self.simulation_thread and self.simulation_thread.is_alive():
            self.simulation_thread.join(timeout=1.0)

    def simulate_from_file(
        self, binary_file: str, chunk_size: int = 1000, delay_ms: float = 10
    ):
        def simulation_thread():
            try:
                file_data = np.fromfile(binary_file, dtype=np.uint32)
                position = 0

                while self.is_active and position < len(file_data):
                    end_pos = min(position + chunk_size, len(file_data))
                    chunk = file_data[position:end_pos]

                    self.live_reader.add_data(chunk)
                    position = end_pos

                    time.sleep(delay_ms / 1000.0)

                print("File simulation completed")
            except Exception as e:
                print(f"Simulation error: {e}")

        self.start_acquisition()
        self.simulation_thread = threading.Thread(target=simulation_thread, daemon=True)
        self.simulation_thread.start()
        return self.simulation_thread
