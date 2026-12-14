"""Tab of the binary browser that shows the filters of the Pixie-16 for one event."""

from pathlib import Path

import numpy as np
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

import pixie16

from ..filter_settings import (
    CFDTHRESH_MAX,
    CFDTHRESH_MIN,
    FASTFILTER_MAX_LEN,
    FASTLENGTH_MIN_LEN,
    SLOWFILTER_MAX_LEN,
    SLOWGAP_MIN_LEN,
    SLOWLENGTH_MIN_LEN,
)
from ..plot import Plot
from .filters import (
    SLOW_FILTER_RANGE_MAX,
    SLOW_FILTER_RANGE_MIN,
    ChannelFilters,
    analyze_event,
    cycle_fraction,
    filters_from_settings,
)

# field of ChannelFilters: (group, label, minimum, maximum)
PARAMETERS = {
    "fast_length": ("Fast filter", "FastLength (FPGA cycles)", FASTLENGTH_MIN_LEN, FASTFILTER_MAX_LEN - 1),
    "fast_gap": ("Fast filter", "FastGap (FPGA cycles)", 1, FASTFILTER_MAX_LEN - FASTLENGTH_MIN_LEN),
    "trigger_threshold": ("Fast filter", "Threshold (ADC units)", 0, 65535),
    "trace_delay": ("Fast filter", "TraceDelay (FPGA cycles)", 0, 4095),
    "external_trigger": ("Fast filter", "External trigger (FTRIGSEL)", None, None),
    "slow_length": ("Energy filter", "SlowLength (steps)", SLOWLENGTH_MIN_LEN, SLOWFILTER_MAX_LEN - SLOWGAP_MIN_LEN),
    "slow_gap": ("Energy filter", "SlowGap (steps)", SLOWGAP_MIN_LEN, SLOWFILTER_MAX_LEN - SLOWLENGTH_MIN_LEN),
    "slow_filter_range": ("Energy filter", "SlowFilterRange", SLOW_FILTER_RANGE_MIN, SLOW_FILTER_RANGE_MAX),
    "peak_sample": ("Energy filter", "PeakSample (steps)", 0, 1023),
    "tau": ("Energy filter", "Tau (µs)", 0.001, 10_000),
    "cfd": ("CFD", "CFD trigger", None, None),
    "cfd_threshold": ("CFD", "CFDThresh", CFDTHRESH_MIN, CFDTHRESH_MAX),
    "cfd_w": ("CFD", "w", 0, 4),
    "cfd_B": ("CFD", "B (samples)", 1, 100),
    "cfd_D": ("CFD", "D (samples)", 1, 100),
    "cfd_L": ("CFD", "L (samples)", 1, 100),
}  # fmt: skip

PANELS = ["fast filter", "CFD", "energy filter"]


def _number(value, digits=1):
    if value is None:
        return "–"
    if isinstance(value, int | np.integer):
        return str(int(value))
    return f"{value:.{digits}f}"


class FilterView(QWidget):
    """The fast filter, the CFD and the energy filter of one event.

    The filters are calculated with `filters.analyze_event` from the
    parameters on the right, which can be taken from a settings file
    (`load_settings`) and changed. All panels share the x axis: the
    samples (2 ns) of the raw trace. Dashed lines mark what the Pixie-16
    reported for the event, solid lines what we calculate.
    """

    def __init__(self, main):
        super().__init__()
        self.main = main
        self.settings_file = None
        self.settings_filters = {}  # channel: ChannelFilters from the file
        self.filters = {}  # channel: ChannelFilters as edited
        self.rows = np.array([], dtype=int)  # rows of main.data of the channel
        self.analysis = None
        self._updating = False

        layout = QHBoxLayout()
        left = QVBoxLayout()
        right = QVBoxLayout()

        top = QHBoxLayout()
        top.addWidget(QLabel("Channel"))
        self.channels = QComboBox()
        self.channels.currentIndexChanged.connect(self.pick_channel)
        top.addWidget(self.channels)
        top.addWidget(QLabel("Event"))
        self.event = QSpinBox()
        self.event.setMinimum(0)
        self.event.setMaximum(0)
        self.event.valueChanged.connect(lambda _: self.update_plot())
        top.addWidget(self.event)
        self.event_count = QLabel("of 0")
        top.addWidget(self.event_count)
        top.addWidget(QLabel("Show:"))
        self.panel_boxes = {}
        for name in PANELS:
            box = QCheckBox(name)
            box.setChecked(True)
            box.toggled.connect(lambda _: self.update_plot())
            self.panel_boxes[name] = box
            top.addWidget(box)
        top.addStretch()
        left.addLayout(top)

        self.plot = Plot(main=main)
        left.addWidget(self.plot)

        self.info = QLabel()
        self.info.setTextFormat(Qt.TextFormat.RichText)
        self.info.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        left.addWidget(self.info)

        self.settings_label = QLabel("No settings file loaded")
        self.settings_label.setWordWrap(True)
        right.addWidget(self.settings_label)
        self.reset_button = QPushButton("Reset to settings file")
        self.reset_button.clicked.connect(self.reset_to_settings)
        self.reset_button.setEnabled(False)
        right.addWidget(self.reset_button)

        self.widgets = {}
        groups = {}
        for name, (group, label, minimum, maximum) in PARAMETERS.items():
            if group not in groups:
                box = QGroupBox(group)
                groups[group] = QFormLayout()
                box.setLayout(groups[group])
                right.addWidget(box)
            if name in ("cfd", "external_trigger"):
                widget = QCheckBox()
                widget.toggled.connect(lambda _, n=name: self.parameter_changed(n))
            else:
                if name in ("trigger_threshold", "tau", "cfd_w"):
                    widget = QDoubleSpinBox()
                    widget.setDecimals(3)
                    if name == "cfd_w":
                        # the firmware uses binary fractions (e.g. 5/16)
                        widget.setDecimals(6)
                        widget.setSingleStep(1 / 16)
                else:
                    widget = QSpinBox()
                widget.setRange(minimum, maximum)
                widget.setKeyboardTracking(False)
                widget.valueChanged.connect(lambda _, n=name: self.parameter_changed(n))
            groups[group].addRow(label, widget)
            self.widgets[name] = widget
        right.addStretch()

        layout.addLayout(left, stretch=4)
        layout.addLayout(right, stretch=1)
        self.setLayout(layout)
        self.show_filters(ChannelFilters())

    # channels and events
    def set_channels(self, channels):
        """Show the channels of a new file."""
        self.channels.blockSignals(True)
        self.channels.clear()
        for c in channels:
            self.channels.addItem(str(c))
        self.channels.blockSignals(False)
        self.pick_channel(self.channels.currentIndex())

    def channel(self):
        text = self.channels.currentText()
        return int(text) if text else None

    def pick_channel(self, i):
        channel = self.channel()
        data = self.main.data
        self.rows = np.array([], dtype=int)
        if channel is not None and data is not None and "trace" in data.columns:
            selected = (data["channel"] == channel) & data["trace"].notna()
            self.rows = np.flatnonzero(selected.to_numpy(dtype=bool))
        self.event.blockSignals(True)
        self.event.setMaximum(max(len(self.rows) - 1, 0))
        self.event.setValue(0)
        self.event.blockSignals(False)
        self.event_count.setText(f"of {len(self.rows)}")
        self.show_filters(self.current_filters())
        self.update_plot()

    def show_row(self, row):
        """Show the event in row `row` of main.data."""
        channel = int(self.main.data["channel"].iat[row])
        index = self.channels.findText(str(channel))
        if index < 0:
            return
        if index != self.channels.currentIndex():
            self.channels.setCurrentIndex(index)
        position = np.flatnonzero(self.rows == row)
        if len(position):
            self.event.setValue(int(position[0]))

    # parameters
    def current_filters(self) -> ChannelFilters:
        channel = self.channel()
        if channel is None:
            return ChannelFilters()
        if channel not in self.filters:
            default = self.settings_filters.get(channel, ChannelFilters())
            self.filters[channel] = default.copy()
        return self.filters[channel]

    def show_filters(self, filters: ChannelFilters):
        self._updating = True
        for name, widget in self.widgets.items():
            value = getattr(filters, name)
            if isinstance(widget, QCheckBox):
                widget.setChecked(bool(value))
            else:
                widget.setValue(value)
        self._updating = False

    def parameter_changed(self, name):
        if self._updating or self.channel() is None:
            return
        widget = self.widgets[name]
        value = widget.isChecked() if isinstance(widget, QCheckBox) else widget.value()
        changed = self.current_filters().copy(**{name: value}).validated()
        self.filters[self.channel()] = changed
        self.show_filters(changed)
        self.update_plot()

    def set_parameter(self, name, value):
        """Set a parameter of the current channel as if it was edited."""
        widget = self.widgets[name]
        if isinstance(widget, QCheckBox):
            widget.setChecked(bool(value))
        else:
            widget.setValue(value)

    def load_settings(self, filename, module=0) -> None:
        """Take the parameters of all channels from a settings file (.set or .json)."""
        settings = pixie16.read.load_settings(Path(filename), module)
        self.settings_file = Path(filename)
        self.settings_filters = dict(enumerate(filters_from_settings(settings)))
        self.settings_label.setText(
            f"Settings: {self.settings_file.name} (module {module})"
        )
        self.reset_button.setEnabled(True)
        self.reset_to_settings()

    def reset_to_settings(self) -> None:
        """Use the parameters of the settings file again, for all channels."""
        self.filters = {}
        self.show_filters(self.current_filters())
        self.update_plot()

    # plots
    def update_plot(self):
        fig = self.plot.fig
        fig.clear()
        self.analysis = None
        self.info.setText("")
        if not len(self.rows):
            self.plot.canvas.draw()
            return
        row = int(self.rows[min(self.event.value(), len(self.rows) - 1)])
        event = self.main.data.iloc[row].to_dict()
        filters = self.current_filters()
        a = analyze_event(np.asarray(event["trace"]), filters, event)
        self.analysis = a
        hw = a.hardware

        panels = [p for p in PANELS if self.panel_boxes[p].isChecked()]
        if "CFD" in panels and a.cfd is None:
            panels.remove("CFD")
        axes = np.atleast_1d(fig.subplots(nrows=1 + len(panels), sharex=True))
        x = np.arange(len(a.trace))

        markers = []  # (sample, color, linestyle, panel)
        if a.fast_trigger is not None:
            markers.append((a.fast_trigger, "C1", "-", "fast filter"))
        if "fast_trigger" in hw:
            markers.append((hw["fast_trigger"], "C1", "--", "fast filter"))
        if a.cfd_zero is not None:
            markers.append((a.cfd_zero, "C2", "-", "CFD"))
        if "cfd_zero" in hw:
            markers.append((hw["cfd_zero"], "C2", "--", "CFD"))
        if a.energy_point is not None:
            markers.append((a.energy_point, "C3", "-", "energy filter"))

        ax = axes[0]
        ax.plot(x, a.trace, drawstyle="steps-mid", color="C0")
        ax.set_ylabel("trace")
        ax.set_title(f"channel {self.channel()}, row {row}")
        for sample, color, style, _ in markers:
            ax.axvline(sample, color=color, linestyle=style)

        for ax, panel in zip(axes[1:], panels):
            if panel == "fast filter":
                ax.plot(x, a.fast_filter, drawstyle="steps-mid", color="C1")
                ax.axhline(a.fast_threshold, color="black", linewidth=0.8)
            elif panel == "CFD":
                ax.plot(x, a.cfd, drawstyle="steps-mid", color="C2")
                ax.axhline(0, color="black", linewidth=0.8)
            else:
                ax.plot(x, a.energy_filter, drawstyle="steps-mid", color="C3")
                if a.energy_point is not None:
                    ax.plot(
                        a.energy_point, a.energy_filter[a.energy_point], "o", color="C3"
                    )
            ax.set_ylabel(panel)
            for sample, color, style, marker_panel in markers:
                if marker_panel == panel:
                    ax.axvline(sample, color=color, linestyle=style)
        axes[-1].set_xlabel("2 ns samples (solid: calculated, dashed: Pixie-16)")
        fig.tight_layout()
        self.plot.canvas.draw()
        self.info.setText(self.info_text(a))

    @staticmethod
    def info_text(a) -> str:
        """Table of the values of the Pixie-16 and the calculated ones."""
        hw = a.hardware
        rows = []

        def cycle(sample):
            return None if sample is None else int(sample) // 5

        rows.append(
            (
                "Fast trigger (FPGA cycle)",
                _number(cycle(hw.get("fast_trigger"))) if "fast_trigger" in hw else "–",
                _number(a.fast_trigger_cycle),
            )
        )
        if a.cfd is not None or "cfd_zero" in hw:

            def cfd(zero):
                cf = cycle_fraction(zero)
                if cf is None:
                    return "–"
                return f"{zero:.2f} (cycle {cf[0]}, fraction {cf[1]:.2f} ns)"

            rows.append(
                ("CFD zero crossing (sample)", cfd(hw.get("cfd_zero")), cfd(a.cfd_zero))
            )
        sums = None
        if a.sums is not None:
            phase = a.phase if a.phase is not None else 0
            sums = a.sums[phase]
            note = "" if a.phase is None else f" (equal, phase {a.phase})"
            calculated = ", ".join(_number(s, 0) for s in sums) + note
        else:
            calculated = "–"
        if "sums" in hw or sums is not None:
            reported = (
                ", ".join(_number(s, 0) for s in hw["sums"]) if "sums" in hw else "–"
            )
            rows.append(("Energy sums S1, S2, S3", reported, calculated))
        rows.append(("Energy", _number(hw.get("energy"), 0), _number(a.energy, 0)))

        cells = "".join(
            f"<tr><td>{name}</td><td>{reported}</td><td>{calculated}</td></tr>"
            for name, reported, calculated in rows
        )
        return (
            "<table cellspacing=6><tr><th></th><th>Pixie-16</th><th>calculated</th></tr>"
            f"{cells}</table>"
        )
