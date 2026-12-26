from pathlib import Path

from PyQt6.QtGui import QIcon, QAction
from PyQt6.QtWidgets import QFileDialog, QVBoxLayout, QWidget

import pixie16

from ..widgets import BaseApp
from .main_widget import CoincidencePlot


class CoincidenceApp(BaseApp):
    """An app that display arbitrary fast trigger positions and all coincidence signals that result.

    It also includes the internal delay from the calculation of the coincidences (added to the validation window).
    """

    def __init__(self, app=None):
        super().__init__(name="Pixie16 Coincidence Visualizer", app=app)

        self.settings_filename = None
        self.settings = None
        self.channels = [0, 1, 2]

        FileButton = QAction(QIcon.fromTheme("document-open"), "Open", self)
        FileButton.setShortcut("Ctrl+O")
        FileButton.setStatusTip("Open settings file")
        FileButton.triggered.connect(lambda x: self.open_file())
        self.file_menu.insertAction(self.file_menu.actions()[0], FileButton)

        self.main_widget = QWidget(self)
        self.vbox = QVBoxLayout()

        self.data = CoincidencePlot(main=self)

        self.info_bar.setText(
            "Change values on the right or click on the graph to change the position of the fast trigger location."
        )

        self.vbox.addLayout(self.data)
        self.vbox.addWidget(self.info_bar)

        self.main_widget.setLayout(self.vbox)
        self.main_widget.setFocus()

        self.setCentralWidget(self.main_widget)

        self.show()

    def open_file(self, filename=None) -> None:
        if filename is None or not isinstance(filename, str | Path):
            self.settings_filename, _ = QFileDialog.getOpenFileName(
                self,
                "Open file",
                str(self.data_path),
                "Settings files (*.json *.set)",
            )
        else:
            self.settings_filename = filename

        # check if cancel was hit in QFileDialog
        if self.settings_filename == "":
            self.settings_filename = None
            return

        self.settings_filename = Path(self.settings_filename)
        self.settings = pixie16.read.load_settings(self.settings_filename, 0)
        if self.settings is None:
            print(f"[Error] could not load settings from {self.settings_filename}")
            return

        # bits 0-15 are the channels of this module, the others the ones of its
        # neighbor, which are not shown (Table 3-7 of the Pixie-16 manual)
        multiplicity_mask = [
            int(x) & 0xFFFF for x in self.settings.get_by_name("MultiplicityMaskL")
        ]
        multiplicity_high = self.settings.get_by_name("MultiplicityMaskH")
        channels = [i for i, x in enumerate(multiplicity_mask) if x != 0]
        if len(channels) < 1:
            print("[Warning] no coincidence setup detected, not loading settings")
            return

        # get all channels that are involved
        all_channels = []
        for c in channels:
            tmp = multiplicity_mask[c]
            tmp = f"{tmp:016b}"
            for i, n in enumerate(reversed(tmp)):
                if int(n):
                    all_channels.append(i)
        self.channels = sorted(set(all_channels))
        self.data.multiplicity = [multiplicity_mask[c] for c in self.channels]

        self.data.channels = self.channels

        self.data.update_channels()

        trigger_delay = self.settings.get_by_name("FtrigoutDelay")
        trigger_stretch = self.settings.get_by_name("FastTrigBackLen")
        validation_delay = self.settings.get_by_name("ExternDelayLen")
        validation_stretch = self.settings.get_by_name("ChanTrigStretch")
        for i, c in enumerate(self.channels):
            values = {
                "Trigger Delay": trigger_delay[c],
                "Trigger Stretch": trigger_stretch[c],
                "Validation Delay": validation_delay[c],
                "Validation Stretch": validation_stretch[c],
                # 0 would be a coincidence without any trigger
                "Multiplicity": max(1, self.get_threshold(int(multiplicity_high[c]))),
            }
            self.data.channel_widgets[i].vstack.value = values

        # use the loaded values for the plot
        self.data.update()

    @staticmethod
    def get_threshold(mask: int) -> int:
        """The number of channels needed for a coincidence, from MultiplicityMaskH.

        Bit 16 selects between the multiplicity trigger (threshold in bits
        17-21) and the coincidence trigger (bits 22-24 for the channels of
        this module).
        """
        if mask >> 16 & 1:
            return mask >> 17 & 0b11111
        return mask >> 22 & 0b111
