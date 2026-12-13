# Python 3.15+ imports these when they are first used (PEP 810); older
# versions ignore __lazy_modules__.
__lazy_modules__ = ["pixie16.read"]

from .. import task
from ...read import StreamDecoder


class ConvertToEvents(task.Task):
    """
    Convert binary list-mode data to events.

    Input: a dict ``{module: array of 32-bit words}`` (e.g. from
    GatherData) or a list with one array per module (e.g. from
    ``control.read_list_mode_fifo`` or DummyData), where the module is the
    position in the list. Each module has its own
    :class:`pixie16.read.StreamDecoder`: events split between chunks are
    completed with the next chunk, and the per-channel consistency checks
    cover the whole run.

    Output: a dict ``{module: pyarrow.Table}`` with one row per event and
    the fixed columns of StreamDecoder. Modules without a complete event
    in this chunk are left out.
    """

    def do_init(self):
        """
        Initializes the task.

        Note:
            This method extends ``Task.do_init``.
        """

        self.decoders = {}

    def do_work(self, data):
        """
        Works for the task.

        Note:
            This method extends ``Task.do_work``.
        """

        items = data.items() if isinstance(data, dict) else enumerate(data)
        out = {}
        for module, words in items:
            if words is None:
                continue
            decoder = self.decoders.setdefault(module, StreamDecoder())
            decoder.put(words)
            table = decoder.pop()
            if len(table):
                out[module] = table
        return out
