import typing

from .. import task


class PickSingleModule(task.Task):
    """Task to pick events from a single module.

    Takes output from, e.g., ConvertToEvents (``{module: table}``) and
    outputs only the table of a single module (nothing if that module
    has no events in this chunk).
    """

    def do_init(self):
        """
        Initializes the task.

        Notes:
            This method extends ``Task.do_init``.
        """

        self.config = {"module": 0}

        # Set default values directly as attributes
        self.module = 2

    def do_configure(self, config: dict):
        """
        Configures the task.

        Notes:
            This method extends ``Task.do_configure``.
        """

        self.module = config.get("module", self.config["module"])

    def do_work(self, datum: typing.Any):
        """
        Works for the task.

        Notes:
            This method extends ``Task.do_work``.
        """
        return datum.get(self.module)
