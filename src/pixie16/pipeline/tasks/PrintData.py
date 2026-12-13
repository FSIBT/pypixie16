import pyarrow as pa

from .. import task


class PrintData(task.Task):
    """
    Prints from the pipeline.
    """

    def do_work(self, datum):
        """Print the data and pass it on.

        For tables of events (pyarrow.Table, or a dictionary of them per
        module) only the number of events is printed.
        """
        if isinstance(datum, pa.Table):
            print(f"{datum.num_rows} events")
        elif isinstance(datum, dict) and all(
            isinstance(t, pa.Table) for t in datum.values()
        ):
            counts = ", ".join(f"module {m}: {t.num_rows}" for m, t in datum.items())
            print(f"events: {counts}")
        else:
            print(datum)
        return datum
