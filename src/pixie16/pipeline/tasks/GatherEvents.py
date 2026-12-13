# Python 3.15+ imports these when they are first used (PEP 810); older
# versions ignore __lazy_modules__.
__lazy_modules__ = ["pyarrow"]

import typing

import pyarrow as pa

from .. import task


DEFAULT_SIZE: int = 1_000_000


class GatherEvents(task.Task):
    """
    Gathers tables of events into tables of at least ``size`` rows.
    """

    def do_init(self):
        """
        Initializes the task.

        Note:
            This method extends ``Task.do_init``.
        """

        self.config = {
            "size": DEFAULT_SIZE,
        }

        # Set default values directly as attributes
        self.size = DEFAULT_SIZE

    def do_configure(self, config: dict):
        """
        Configures the task.

        Note:
            This method extends ``Task.do_configure``.
        """

        self.size = config.get("size", self.config["size"])

    def do_start(self):
        """
        Starts the task.

        Note:
            This method extends ``Task.do_start``.
        """

        self.count = 0
        self.queue = []
        self.rows = 0

    def do_work(self, datum: typing.Any):
        """
        Works for the task.

        Note:
            This method extends ``Task.do_work``.
        """

        self.queue.append(datum)
        self.rows += len(datum)

        if self.rows >= self.size:
            out = pa.concat_tables(self.queue)
            self.queue = []
            self.rows = 0
            self.count += 1

            return out

        self.report(
            {
                "gathered data": self.count,
                "gathered queue": self.rows,
            }
        )

    def do_stop(self):
        """
        Stops the task.

        Note:
            This method extends ``Task.do_stop``.
        """

        if self.queue:
            self.send(pa.concat_tables(self.queue))
            self.report(
                {
                    "gathered data": self.count,
                    "gathered queue": self.rows,
                }
            )
            self.queue = []
            self.rows = 0
