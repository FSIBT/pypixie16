# Python 3.15+ imports these when they are first used (PEP 810); older
# versions ignore __lazy_modules__.
__lazy_modules__ = ["pyarrow"]

import numpy as np
import pyarrow as pa

from .. import task
from ..unix_time import UnixTime


DEFAULT_SORT_SIZE: int = 10_000
DEFAULT_SORT_NUMBER_TO_SORT: int = 8_000
DEFAULT_SORT_START_TIME: int = 0
DEFAULT_SORT_ALL_START_TIME: list[int] = None


class SortEvents(task.Task):
    """Task to sort events by timestamp.

    This task takes tables of events (``pyarrow.Table``, e.g. from
    ConvertToEvents/PickSingleModule or LoadFiles) and adds a column
    ``chunk_timestamp`` (float64), which is roughly the unix time
    stamp of the event (see :class:`pixie16.pipeline.UnixTime`). For a run that wasn't
    paused, the `chunk timestamp` will just be the normal time stamp
    plus the unix timestamp from the beginning of the run.

    The task will add incoming events to an internal list and once a
    certain number, M, of events has been reached, it will sort the
    events and send the first N off. Normally N<M, so that some events
    are held back since they might need to be sorted together with new
    events that will come in next.

    In case the event input stream comes from a run that has been
    paused and restarted, the timestamps in the event stream might
    have reset to start counting again at zero. However, we want the
    chunk time to be roughly the real time, so we have to add special
    code to handle this.

    For this to work, we detect whenever the timestamps go back to
    zero (our proxy for this is to test if the current event's timestamp
    is more than 20s before the last event, which should only happen
    if the counter did reset).

    We supply several options through the init variable
    `all_start_times` to handle the chunk time:

    1. `all_start_times` is None
       In this case, we just use the system time.time() for this event
       and calculate the following events `chunk time` by adding the
       delta t calculated from the pixie timestamp.
       This mode should be used during data acquisition.
       If one starts/stops the data acquisition, one should also write
       down all the start time, so that one can rerun the binary convertion
       later by using the next mode.
    2. `all_start_times` is a list of unix time stamps
       In this case, we use a value from the list whenever we notice a
       reset in the timestamps and otherwise handle delta t's as above.
       This mode can be used when binary data as to be converted again and
       the original time stamps should be recreated.
    3. `all_start_times` is a float > 0
       This mode can be used to estimate times when binary data needs to be
       converted again, but start times for b) are not available.
       In this case, we just ignore the negative dt at the point of
       the reset and keep adding positive dt to the `chunk time` and also
       add the value of `all_start_times` at the time of the reset. The value
       should be an estimate of how long it took between stopping and re-starting
       the data acquisition.

    """

    def do_init(self):
        """
        Initializes the task.

        Notes:
            This methods extends ``Task.do_init``.
        """

        self.data = []  # tables held back, with chunk_timestamp
        self.held = 0  # number of rows in self.data
        self.count = 0
        self.report_time_queue = None
        self.config = {
            "sort_size": DEFAULT_SORT_SIZE,
            "sort_number_to_sort": DEFAULT_SORT_NUMBER_TO_SORT,
            "sort_start_time": DEFAULT_SORT_START_TIME,
            "sort_all_start_time": DEFAULT_SORT_ALL_START_TIME,
        }
        # defaults, in case the task is not configured
        self.N_to_sort = DEFAULT_SORT_NUMBER_TO_SORT
        self.sort_size = DEFAULT_SORT_SIZE
        self.unix_time = UnixTime(DEFAULT_SORT_START_TIME, DEFAULT_SORT_ALL_START_TIME)

    def do_configure(self, config_dict: dict):
        """
        Configures the task.

        The state of the Unix time calculation (e.g. the number of
        resets) is kept; only the start time and ``all_start_times``
        are set.

        Notes:
            This methods extends ``Task.do_configure``.
        """
        self.N_to_sort = config_dict.get(
            "sort_number_to_sort", self.config["sort_number_to_sort"]
        )
        self.sort_size = config_dict.get("sort_size", self.config["sort_size"])
        self.unix_time.start_time = config_dict.get(
            "sort_start_time", self.config["sort_start_time"]
        )
        self.unix_time.all_start_times = config_dict.get(
            "sort_all_start_time", self.config["sort_all_start_time"]
        )
        if "sort_start_time" in config_dict:
            self.unix_time.report_times = [self.unix_time.start_time]

    @property
    def report_times(self) -> list:
        return self.unix_time.report_times

    def _sorted(self) -> pa.Table:
        """All held rows, sorted by chunk_timestamp (stable)."""
        table = pa.concat_tables(self.data) if len(self.data) > 1 else self.data[0]
        order = np.argsort(table.column("chunk_timestamp").to_numpy(), kind="stable")
        return table.take(order)

    def do_work(self, table: pa.Table):
        """
        Works for the task.

        Adds the chunk_timestamp column. Whenever more than
        `self.sort_size` events are held, sort them by time and pass
        the first `self.N_to_sort` events to the next `Task`. The rest
        is held back, since they might need to be sorted with the next
        incoming table.

        Notes:
            This methods extends ``Task.do_work``.
        """
        if table is None or not len(table):
            return
        chunk_timestamp = self.unix_time.add(table.column("timestamp").to_numpy())
        self.data.append(
            table.append_column("chunk_timestamp", pa.array(chunk_timestamp))
        )
        self.held += len(table)

        while self.held > self.sort_size:
            table = self._sorted()
            out = table.slice(0, self.N_to_sort)
            rest = table.slice(self.N_to_sort)
            self.data = [rest] if len(rest) else []
            self.held = len(rest)
            if not self._is_final:
                self.send(out)
                self.count += 1

    def do_stop(self):
        """
        Stops the task and handle the final data
        """
        if self.data:
            table = self._sorted()
            if not self._is_final:
                self.send(table)
        if self.report_time_queue:
            self.report_time_queue.put(self.report_times)
        self.data = []
        self.held = 0
