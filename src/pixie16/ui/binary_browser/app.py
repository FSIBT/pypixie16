from collections import Counter, defaultdict
from pathlib import Path

from fast_histogram import histogram1d
import numpy as np
import pandas as pd
from PyQt6.QtGui import QIcon, QAction
from PyQt6.QtWidgets import (
    QFileDialog,
    QTabWidget,
    QTableView,
    QVBoxLayout,
    QWidget,
)

import pixie16

from ..widgets import BaseApp
from ..helper import busy_cursor
from ..plot import Plot
from .channel_select import ChannelSelect
from .trace_analysis import FastTrigger
from .filter_view import FilterView
from .filters import module_from_filename, settings_file_for
from .data_model import BinaryDataModel


class BinaryApp(BaseApp):
    """The main window"""

    def __init__(self, app=None):
        super().__init__(name="Pixie16 Binary File Browser", app=app)

        self.filename = None
        self.channels = []
        self.selected_channels = []
        self.data = None  # DataFrame from pixie16.read.read_list_mode_data
        self.model = None

        FileButton = QAction(QIcon.fromTheme("document-open"), "Open", self)
        FileButton.setShortcut("Ctrl+O")
        FileButton.setStatusTip("Open binary file")
        FileButton.triggered.connect(lambda x: self.open_file())
        self.file_menu.insertAction(self.file_menu.actions()[0], FileButton)

        self.settings_menu = self.menuBar().addMenu("&Settings")
        self.load_settings_action = QAction("Load settings file...", self)
        self.load_settings_action.setStatusTip(
            "Take the filter parameters from a settings file (.set or .json)"
        )
        self.load_settings_action.triggered.connect(lambda x: self.load_settings_file())
        self.settings_menu.addAction(self.load_settings_action)
        self.reset_settings_action = QAction("Reset to settings file", self)
        self.reset_settings_action.setStatusTip(
            "Use the filter parameters of the settings file again"
        )
        self.reset_settings_action.triggered.connect(
            lambda x: self.filterview.reset_to_settings()
        )
        self.reset_settings_action.setEnabled(False)
        self.settings_menu.addAction(self.reset_settings_action)

        self.main_widget = QWidget(self)
        self.main_window = QVBoxLayout()

        self.tabs = QTabWidget()

        self.main_window.addWidget(self.tabs)
        self.main_window.addWidget(self.info_bar)

        self.main_widget.setLayout(self.main_window)
        self.main_widget.setFocus()
        self.setCentralWidget(self.main_widget)

        self.datatab = QWidget()
        self.datatab_layout = QVBoxLayout()

        self.channel_select = ChannelSelect(main=self)

        self.dataview = QTableView()
        self.dataview.setSortingEnabled(True)
        self.dataview.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)

        self.datatab_layout.addLayout(self.channel_select)
        self.datatab_layout.addWidget(self.dataview)
        self.datatab.setLayout(self.datatab_layout)

        self.traces = Plot(main=self)
        self.mca = Plot(main=self)
        self.fasttrigger = FastTrigger(main=self)
        self.filterview = FilterView(main=self)

        self.tabs.addTab(self.datatab, "Binary data")
        self.tabs.addTab(self.traces, "Traces")
        self.tabs.addTab(self.mca, "MCA")
        self.tabs.addTab(self.fasttrigger, "Fast Trigger/Energy")
        self.tabs.addTab(self.filterview, "Filters")

        self.tabs.currentChanged.connect(self.tab_change)

        self.show()

    def open_file(self, filename=None) -> None:
        if filename is None or not isinstance(filename, str | Path):
            self.filename, _ = QFileDialog.getOpenFileName(
                self, "Open file", str(self.data_path), "Binary files (*.bin)"
            )
        else:
            self.filename = filename

        # check if cancel was hit in QFileDialog
        if self.filename == "":
            self.filename = None
            return

        self.filename = Path(self.filename)
        with busy_cursor(self.app):
            # a browser should show any file, even one with mixed settings
            self.data = pixie16.read.read_list_mode_data(
                self.filename, check_consistency=False
            )
            self.parse_data()
            self.set_data_model()
            self.update_gui()
            # the GUIs save the settings next to the data
            settings = settings_file_for(self.filename)
            if settings is not None:
                self.load_settings_file(
                    settings, module=module_from_filename(self.filename)
                )

        # count events per channel
        tmp = Counter(self.data["channel"].tolist())
        summary = "  ".join(f"{k}:{v}" for k, v in sorted(tmp.items()))
        gamma_sum = 0
        for ch, cnt in sorted(tmp.items()):
            if ch < 9:
                gamma_sum += cnt
        gamma_sum_str = "".join(f"Gamma events: {gamma_sum}")

        if self.filename:
            self.info_bar.setText(
                f"{self.filename.name}    {summary}    {gamma_sum_str}"
            )

    def load_settings_file(self, filename=None, module: int = 0) -> bool:
        """Take the filter parameters of all channels from a settings file.

        Without a filename, ask for one. Returns True if a file was loaded.
        """
        if filename is None or not isinstance(filename, str | Path):
            filename, _ = QFileDialog.getOpenFileName(
                self,
                "Load settings file",
                str(self.filename.parent if self.filename else self.data_path),
                "Settings files (*.set *.json)",
            )
            if not filename:
                return False
            module = module_from_filename(self.filename) if self.filename else 0
        try:
            self.filterview.load_settings(filename, module=module)
        except Exception as e:
            self.info_bar.setText(f"Cannot load settings file {filename}: {e}")
            return False
        self.reset_settings_action.setEnabled(True)
        return True

    def parse_data(self):
        self.channels = sorted(set(self.data["channel"].tolist()))
        self.data = self.data.sort_values("timestamp", kind="stable").reset_index(
            drop=True
        )

    def trace(self, row: int) -> np.ndarray | None:
        """The trace of an event (a row of self.data), None if it has none."""
        if "trace" not in self.data.columns:
            return None
        value = self.data["trace"].iat[row]
        if value is None or value is pd.NA:
            return None
        return np.asarray(value)

    def set_data_model(self):
        self.model = BinaryDataModel(self.data)
        self.dataview.setModel(self.model)

    def update_gui(self):
        # new data: recreate the MCA plots next time the tab is shown
        self.mca.update = True
        self.fasttrigger.add_channels()
        self.filterview.set_channels(self.channels)

        self.channel_select.clear_channels()
        # by default show all channels of the new file
        self.selected_channels = []
        self.channel_select.add_channels()

    def tab_change(self, i):
        if self.data is None or self.data.empty:
            return
        if not self.model:
            return

        indexes = self.dataview.selectionModel().selectedRows()
        if self.tabs.widget(i) is self.filterview:
            # show the first selected event that has a trace
            for index in sorted(indexes):
                if self.trace(index.row()) is not None:
                    self.filterview.show_row(index.row())
                    break
            return
        if i == 1:  # plot traces
            self.traces.fig.clear()
            self.traces.canvas.draw()
            # get list of channels in selections
            channels = self.data["channel"].to_numpy()
            selected_channels = [
                int(channels[index.row()])
                for index in sorted(indexes)
                if not self.dataview.isRowHidden(index.row())
            ]
            # make unique
            selected_channels = list(set(selected_channels))

            if not selected_channels:
                return

            self.traces.fig.clear()
            self.traces.axes = self.traces.fig.subplots(
                nrows=len(selected_channels), sharex=True
            )
            if not isinstance(self.traces.axes, np.ndarray):
                self.traces.axes = np.array([self.traces.axes])
            for index in sorted(indexes):
                row = index.row()
                if self.dataview.isRowHidden(row):
                    continue
                channel = int(channels[row])
                trigger_pos = selected_channels.index(channel)
                trace = self.trace(row)
                if trace is not None:
                    self.traces.axes[trigger_pos].plot(trace)
            for i, channel in enumerate(selected_channels):
                self.traces.axes[i].set_title(f"channel {channel}")
            self.traces.fig.tight_layout()
            self.traces.canvas.draw()
        if i == 2:  # MCA spectra
            if self.mca.update:
                self.mca.fig.clear()
                # subplots returns a single Axes (not an array) for one channel
                self.mca.axes = np.atleast_1d(
                    self.mca.fig.subplots(nrows=len(self.channels), sharex=True)
                )
                # create list of energies for each channel
                energies = defaultdict(list)
                bins = 512
                rebin_factor = 32 * 1024 / 512
                for c, e in zip(
                    self.data["channel"].tolist(), self.data["energy"].tolist()
                ):
                    energies[c].append(e / rebin_factor)
                X = np.linspace(0, bins - 1, bins)
                for i, [c, ax] in enumerate(zip(self.channels, self.mca.axes)):
                    tmp = histogram1d(energies[c], bins=bins, range=[0, bins - 1])
                    ax.plot(X, tmp)
                    ax.set_ylabel("Counts/bin")
                    ax.set_title(f"Channel {c}")
                ax.set_xlabel("Energy [a.u.]")
                self.mca.fig.tight_layout()
                self.mca.canvas.draw()
                self.mca.update = False

    def click_channel(self, channel, button):
        if channel == "all" and button.isChecked():
            # copy, so that hiding a channel later does not modify self.channels
            self.selected_channels = list(self.channels)
        elif channel == "all" and not button.isChecked():
            self.selected_channels = []
        else:
            if button.isChecked() and channel not in self.selected_channels:
                self.selected_channels.append(channel)
            elif not button.isChecked() and channel in self.selected_channels:
                self.selected_channels.remove(channel)

        self.channel_select.update_button_status()
        self.update_channel_selection()

    def update_channel_selection(self):
        if self.data is None:
            return
        for i, channel in enumerate(self.data["channel"].tolist()):
            if channel in self.selected_channels:
                self.dataview.showRow(i)
            else:
                self.dataview.hideRow(i)
