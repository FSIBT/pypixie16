"""Unix time of list-mode events (the ``chunk_timestamp`` column)."""

from collections.abc import Sequence
import time

import numpy as np

# a timestamp more than this many seconds before the previous one means
# that the module's clock was reset (the run was stopped and restarted)
RESET_THRESHOLD = 20
# estimated pause (s) at a reset when no more start times are known
ESTIMATED_PAUSE = 35


class UnixTime:
    """Turn the timestamps of an event stream into Unix times.

    The first event gets ``start_time``; later events add the time since
    the first event of their segment. A segment ends where the clock was
    reset, i.e. where a timestamp is more than 20 s before the previous
    one. ``all_start_times`` says what the next segment starts at:

    1. ``None``: the current time (``time.time()``). Use this while
       taking data, and write down the start times.
    2. A list of Unix times: entry ``n`` for the segment after the n-th
       reset (entry 0 is the start of the run). If the list runs out,
       an error is printed and the start is estimated as in 3, with
       a pause of 35 s.
    3. A number: the previous segment's start plus its length plus this
       number, an estimate of the pause between stopping and starting.

    The state carries over between calls to :meth:`add`, so the stream
    can come in chunks.
    """

    def __init__(
        self,
        start_time: float = 0,
        all_start_times: Sequence[float] | float | None = None,
    ):
        self.start_time = start_time
        self.all_start_times = all_start_times
        self.first_timestamp = None  # s, first event of the segment
        self.last_timestamp = 0.0  # s, last event so far
        self.number_of_resets = 0
        self.report_times = [start_time]

    def add(self, timestamps_ns) -> np.ndarray:
        """Unix times (s, float64) for the next chunk of timestamps (ns)."""
        ts = np.asarray(timestamps_ns).astype(np.float64) * 1e-9
        out = np.empty(len(ts), dtype=np.float64)
        if not len(ts):
            return out
        if self.first_timestamp is None:
            self.first_timestamp = float(ts[0])

        previous = np.empty_like(ts)
        previous[0] = self.last_timestamp
        previous[1:] = ts[:-1]
        resets = np.flatnonzero(ts + RESET_THRESHOLD < previous)

        begin = 0
        for end in [*resets, len(ts)]:
            if end > begin:
                out[begin:end] = self.start_time + ts[begin:end] - self.first_timestamp
            if end == len(ts):
                break
            self.last_timestamp = float(ts[end - 1]) if end else self.last_timestamp
            self._reset(float(ts[end]))
            begin = end
        self.last_timestamp = float(ts[-1])
        return out

    def _reset(self, timestamp: float) -> None:
        """Start a new segment at ``timestamp`` (s)."""
        self.number_of_resets += 1
        length = self.last_timestamp - self.first_timestamp
        starts = self.all_start_times
        if starts is None:
            self.start_time = time.time()
        elif isinstance(starts, list | tuple):
            if self.number_of_resets >= len(starts):
                print(
                    "[red]ERROR[/] SortEvents: detected more list mode starts than "
                    "given timestamps. Estimating time offset"
                )
                self.start_time += length + ESTIMATED_PAUSE
            else:
                self.start_time = starts[self.number_of_resets]
        elif isinstance(starts, int | float):
            self.start_time += length + starts
            self.report_times.append(self.start_time)
        else:
            print(
                "[red]ERROR[/] unknown type for all_start_times in SortEvents... "
                "cannot continue!!! "
            )
        self.first_timestamp = timestamp
