from .. import task
from ... import read


class ConvertToEvents(task.Task):
    """
    Convert binary list-mode data to events.

    Input: a dict ``{module: array of 32-bit words}`` (e.g. from
    GatherData) or a list with one array per module (e.g. from
    ``control.read_list_mode_fifo`` or DummyData), where the module is the
    position in the list. Events split between chunks are completed with
    the next chunk.

    Output: a dict ``{module: list of events}``.
    """

    def do_init(self):
        """
        Initializes the task.

        Note:
            This method extends ``Task.do_init``.
        """

        self.list_mode_readers = {}

    def do_work(self, data):
        """
        Works for the task.

        Note:
            This method extends ``Task.do_work``.
        """

        items = data.items() if isinstance(data, dict) else enumerate(data)
        for key, val in items:
            if key not in self.list_mode_readers:
                reader = read.StreamReader()
                self.list_mode_readers[key] = read.ListModeDataReader(reader)
            self.list_mode_readers[key].reader.put(val)

        tmp = {mod: reader.pop_all() for mod, reader in self.list_mode_readers.items()}

        return tmp
