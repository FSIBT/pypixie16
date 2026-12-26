"""A data acquisition window with your own task and a live spectrum.

Run it with `python daq_with_spectrum.py` and press the start button. It
uses recorded data, so no Pixie-16 is needed.
"""

import sys
import time

import numpy as np
import pyqtgraph as pg

from pixie16.pipeline.task import Task
from pixie16.ui import DataAcquisition, QApplication

EDGES = np.linspace(0, 32_000, 401)


class Spectrum(Task):
    """Counts the events and fills an energy histogram for each channel."""

    def do_start(self):
        self.start_time = time.time()
        self.events = 0
        self.spectra = {}

    def do_work(self, table):
        channels = table.column("channel").to_numpy()
        energies = table.column("energy").to_numpy()
        for channel in np.unique(channels).tolist():
            counts, _ = np.histogram(energies[channels == channel], EDGES)
            self.spectra[channel] = self.spectra.get(channel, 0) + counts
        self.events += len(table)
        self.report(
            {
                "events": self.events,  # shown in the table of tasks
                "runtime": int(time.time() - self.start_time),  # progress bar
                "meta-spectra": self.spectra,  # "meta-": not shown in the table
            }
        )


class DaqWithSpectrum(DataAcquisition):
    def on_mode_change(self, idx):
        self.clear_table()
        self.pipeline.connect(
            ["DummyData", "ConvertToEvents", "PickSingleModule", "Spectrum"]
        )

    def create_plot_area(self):
        self.plot = pg.PlotWidget(background="w", title="Energy spectrum")
        self.plot.setLabels(left="Counts", bottom="Energy (ADC units)")
        self.plot.addLegend(offset=(-10, 10))
        self.plot.setMinimumHeight(260)
        self.task_table.setMinimumHeight(160)
        self.task_table.setColumnWidth(0, 130)
        self.curves = {}
        self.layout.addWidget(self.plot)

    def update_status(self):  # called four times per second
        super().update_status()
        spectra = self.pipeline.reports.get("Spectrum", {}).get("meta-spectra", {})
        for channel, counts in spectra.items():
            if channel not in self.curves:
                self.curves[channel] = self.plot.plot(
                    stepMode="center",
                    pen=pg.mkPen(["#1f77b4", "#d95f02"][channel % 2], width=2),
                    name=f"Channel {channel}",
                )
            self.curves[channel].setData(EDGES, counts)


if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = DaqWithSpectrum(app)
    window.show()
    sys.exit(app.exec())
