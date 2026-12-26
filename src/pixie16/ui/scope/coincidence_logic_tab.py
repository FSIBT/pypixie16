"""
Coincidence logic tab with binary waveform visualization
"""

import numpy as np
from collections import deque
from dataclasses import dataclass, field
import time
import json
import csv
import os

from PyQt6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QFormLayout,
    QGroupBox,
    QLabel,
    QDoubleSpinBox,
    QComboBox,
    QPushButton,
    QMessageBox,
    QSizePolicy,
    QCheckBox,
)
from PyQt6.QtCore import QTimer, pyqtSignal, QMutex, QMutexLocker
import pyqtgraph as pg

from ...analyze import calculate_filter

# length of a trigger pulse (one FPGA cycle)
PULSE_NS = 10

# time from the overlap of the stretched triggers in the System FPGA until the
# coincidence trigger is back at the channel
COINCIDENCE_DELAY_NS = 110

# sample of the trace at which the module triggered
TRIGGER_SAMPLE = 100


@dataclass(eq=False)
class TriggeredEvent:
    """The latest event of a channel, kept until its partner arrives."""

    timestamp: float
    trace_length: int
    trigger_index: int
    coincident: bool = False
    results: dict = field(default_factory=dict)


class BinaryHistogramData:
    def __init__(self, time_bins=500, time_range_ns=10000):
        self.time_bins = time_bins
        self.time_range_ns = time_range_ns
        # Dynamic range: will be set from first trace's time axis
        self.bin_edges = None
        self.range_set = False

        # Histogram for each logic step
        self.logic_steps = [
            "local_fast_trigger",
            "fast_trigger_bp",
            "chan_trig",
            "chan_validation_trig",
            "local_fast_for_processing",
            "validated_trig_for_processing",
        ]
        self.histograms = {s: np.zeros(time_bins) for s in self.logic_steps}

        self.total_events = 0

    def _ensure_bins(self, time_axis):
        if not self.range_set:
            t_min = time_axis[0]
            t_max = time_axis[-1]
            if t_min >= t_max:
                return  # Degenerate axis — skip until we get a valid one
            self.bin_edges = np.linspace(t_min, t_max, self.time_bins + 1)
            self.range_set = True

    def add_event(self, results):
        """Add all signals of one event."""
        for step in self.logic_steps:
            self._add_signal(results["time_axis"], results[step], step)
        self.total_events += 1

    def replace_event(self, old, new):
        """Replace the signals of an event that was added before."""
        for step in self.logic_steps:
            self._add_signal(old["time_axis"], old[step], step, weight=-1)
            self._add_signal(new["time_axis"], new[step], step)

    def _add_signal(self, time_axis, binary_data, step_name, weight=1):
        self._ensure_bins(time_axis)

        # Find where signal is HIGH (value = 1)
        high_indices = np.where(binary_data > 0)[0]

        if len(high_indices) > 0 and self.bin_edges is not None:
            high_times = time_axis[high_indices]
            try:
                hist, _ = np.histogram(high_times, bins=self.bin_edges)
                self.histograms[step_name] += weight * hist
            except (ValueError, TypeError):
                pass  # bin_edges became invalid (e.g. cleared by another thread)

    def get_histogram(self, step_name, normalize=False):
        if step_name not in self.histograms:
            return None, None
        if self.bin_edges is None:
            return None, None

        hist = self.histograms[step_name].copy()

        if normalize and self.total_events > 0:
            hist = hist / self.total_events

        # Return histogram and bin centers
        bin_centers = (self.bin_edges[:-1] + self.bin_edges[1:]) / 2
        return bin_centers, hist

    def clear(self):
        for key in self.histograms:
            self.histograms[key].fill(0)
        self.total_events = 0
        self.bin_edges = None
        self.range_set = False


class DualChannelBinaryData:
    def __init__(self, maxlen=100):
        self.maxlen = maxlen
        self.mutex = QMutex()

        self.logic_steps = [
            "local_fast_trigger",
            "fast_trigger_bp",
            "chan_trig",
            "chan_validation_trig",
            "local_fast_for_processing",
            "validated_trig_for_processing",
        ]

        self.ch_a_data = {step: deque(maxlen=maxlen) for step in self.logic_steps}
        self.ch_b_data = {step: deque(maxlen=maxlen) for step in self.logic_steps}

        self.ch_a_time_axis = None
        self.ch_b_time_axis = None

        # Histogram persistence data
        self.ch_a_histogram = BinaryHistogramData()
        self.ch_b_histogram = BinaryHistogramData()

    def _channel(self, channel_id):
        if channel_id == "A":
            return self.ch_a_data, self.ch_a_histogram
        return self.ch_b_data, self.ch_b_histogram

    def _set_time_axis(self, channel_id, time_axis):
        if channel_id == "A":
            self.ch_a_time_axis = time_axis
        else:
            self.ch_b_time_axis = time_axis

    def add_channel_data(self, channel_id, results):
        """Add the signals of a new event."""
        with QMutexLocker(self.mutex):
            storage, histogram = self._channel(channel_id)
            for step in self.logic_steps:
                storage[step].append(results[step])
            self._set_time_axis(channel_id, results["time_axis"])
            histogram.add_event(results)

    def replace_channel_data(self, channel_id, old, new):
        """Replace the latest event, once its partner has arrived.

        Does nothing if the event is not there anymore (data was cleared).
        """
        with QMutexLocker(self.mutex):
            storage, histogram = self._channel(channel_id)
            step = self.logic_steps[0]
            if not storage[step] or storage[step][-1] is not old[step]:
                return
            for step in self.logic_steps:
                storage[step][-1] = new[step]
            self._set_time_axis(channel_id, new["time_axis"])
            histogram.replace_event(old, new)

    def get_latest_data(self):
        with QMutexLocker(self.mutex):
            return {
                "ch_a": {
                    step: list(data)[-1] if data else None
                    for step, data in self.ch_a_data.items()
                },
                "ch_b": {
                    step: list(data)[-1] if data else None
                    for step, data in self.ch_b_data.items()
                },
                "ch_a_time_axis": self.ch_a_time_axis,
                "ch_b_time_axis": self.ch_b_time_axis,
            }

    def get_histogram_data(self, channel_id, normalize=False):
        with QMutexLocker(self.mutex):
            if channel_id == "A":
                histogram = self.ch_a_histogram
            elif channel_id == "B":
                histogram = self.ch_b_histogram
            else:
                return {}

            histograms = {}
            for step in self.logic_steps:
                bin_centers, hist = histogram.get_histogram(step, normalize)
                if hist is not None:
                    histograms[step] = (bin_centers, hist)

            return histograms, histogram.total_events

    def clear(self):
        with QMutexLocker(self.mutex):
            for step in self.logic_steps:
                self.ch_a_data[step].clear()
                self.ch_b_data[step].clear()
            self.ch_a_time_axis = None
            self.ch_b_time_axis = None
            self.ch_a_histogram.clear()
            self.ch_b_histogram.clear()


class CoincidenceLogicTab(QWidget):
    parameter_changed = pyqtSignal(str, object, int, int)
    request_controls_widget = pyqtSignal(object)

    def __init__(self, channels=None, hardware_manager=None, parent=None):
        super().__init__(parent)

        self.channels = channels or list(range(16))
        self.hardware_manager = hardware_manager

        # Reference channel selection: which channel is the t=0 reference
        self.reference_channel_id = "A"  # 'A' or 'B'

        if len(self.channels) < 2:
            self.channels = list(range(2))

        # Event storage
        self.event_buffer = deque(maxlen=50000)
        # one dictionary for each coincidence, see _add_coincidence
        self.coincidence_events = deque(maxlen=10000)

        self.coincidence_mode = False

        # Channel selection
        self.channel_a = self.channels[0]
        self.channel_b = (
            self.channels[1] if len(self.channels) > 1 else self.channels[0]
        )

        # Display mode for time alignment visualization
        self.display_mode = "trigger_aligned"  # Default mode

        # Always enabled
        self.binary_logic_enabled = True

        # Histogram settings
        self.show_histograms = True
        self.histogram_normalize = False
        self.histogram_alpha = 0.3  # Transparency
        self.auto_scale = True  # Auto-scale the plot axes

        # Hardware timing parameters (ns)
        # These are read from hardware or can be adjusted manually
        self.hardware_params = {
            "fast_L": 2,
            "fast_G": 2,
            "fast_threshold": 100,
            "fast_trig_backplane_delay": 0,
            "fast_trig_backplane_len": 200,
            # long enough to validate both channels, see section 7 of the
            # Pixie-16 manual
            "chan_trig_stretch": 250,
            "external_delay_len": 310,
        }

        self.sampling_period_ns = 2.0
        self.fpga_period_ns = 10.0

        self.binary_data = DualChannelBinaryData(maxlen=100)

        self.update_timer = QTimer(self)
        self.update_timer.setSingleShot(False)
        self.update_timer.timeout.connect(self.update_visualization)

        self.reference_lines = []
        # Pre-created PlotDataItems keyed by (channel_id, step_name).
        # Created once in setup_plot, updated via setData() — never cleared.
        self.trace_items = {}
        self._histogram_fill_items = []

        self.ch_a_event_count = 0
        self.ch_b_event_count = 0
        self.coincidence_count = 0
        self._data_dirty = False  # Set True when new data arrives, cleared after redraw

        # The latest event of each channel, to find coincidences
        self._last_event = {"A": None, "B": None}
        self.validation_stats = self._empty_stats()
        self.last_update_time = time.time()

        self.controls_widget = None
        self.params_label = None  # part of the controls

        self.init_ui()
        self.setup_plot()

        # Use remote desktop detection for timer interval
        is_remote_desktop = (
            os.environ.get("NXSESSIONID") is not None
            or "nomachine" in os.environ.get("NX_CLIENT", "").lower()
        )
        interval = 500 if is_remote_desktop else 100
        # Only set the interval here; the timer runs while acquiring or
        # replaying (TracesPlotter.start_live_updates starts it).
        self.update_timer.setInterval(interval)
        print(
            f"PIXIE-16 Binary Logic initialized - Ch{self.channel_a}(A) vs Ch{self.channel_b}(B), timer: {interval}ms"
        )

    @staticmethod
    def _empty_stats():
        return {
            channel_id: {"total_events": 0, "coincident": 0, "validated": 0}
            for channel_id in ("A", "B")
        }

    def _reset_results(self):
        """Forget all results, for example since they used other settings."""
        self.binary_data.clear()
        self.coincidence_events.clear()
        self.ch_a_event_count = 0
        self.ch_b_event_count = 0
        self.coincidence_count = 0
        self._last_event = {"A": None, "B": None}
        self.validation_stats = self._empty_stats()

    def init_ui(self):
        layout = QVBoxLayout()

        histogram_group = self.create_histogram_controls()
        layout.addWidget(histogram_group)

        binary_group = self.create_binary_visualization()
        layout.addWidget(binary_group)

        control_layout = self.create_control_buttons()
        layout.addLayout(control_layout)

        self.setLayout(layout)

    def create_coincidence_controls_widget(self):
        if self.controls_widget is not None:
            return self.controls_widget

        widget = QWidget()
        layout = QVBoxLayout()
        layout.setContentsMargins(5, 5, 5, 5)
        layout.setSpacing(5)

        # Channel Selection
        channel_group = QGroupBox("Channel Selection")
        channel_layout = QFormLayout()
        channel_layout.setFieldGrowthPolicy(
            QFormLayout.FieldGrowthPolicy.FieldsStayAtSizeHint
        )
        channel_layout.setVerticalSpacing(6)
        channel_layout.setHorizontalSpacing(8)

        self.ch_a_combo = QComboBox()
        for ch in self.channels:
            self.ch_a_combo.addItem(f"Ch {ch}")
        if self.channel_a in self.channels:
            self.ch_a_combo.setCurrentIndex(self.channels.index(self.channel_a))
        self.ch_a_combo.currentIndexChanged.connect(self.update_channel_a)
        channel_layout.addRow("Channel A:", self.ch_a_combo)

        self.ch_b_combo = QComboBox()
        for ch in self.channels:
            self.ch_b_combo.addItem(f"Ch {ch}")
        if self.channel_b in self.channels:
            self.ch_b_combo.setCurrentIndex(self.channels.index(self.channel_b))
        self.ch_b_combo.currentIndexChanged.connect(self.update_channel_b)
        channel_layout.addRow("Channel B:", self.ch_b_combo)

        self.ref_channel_combo = QComboBox()
        self.ref_channel_combo.addItems(["Channel A", "Channel B"])
        self.ref_channel_combo.setCurrentIndex("AB".index(self.reference_channel_id))
        self.ref_channel_combo.currentIndexChanged.connect(
            self.update_reference_channel
        )
        channel_layout.addRow("Reference Ch:", self.ref_channel_combo)

        self.display_mode_combo = QComboBox()
        self.display_mode_combo.addItems(
            [
                "Trigger-Aligned (Both at t=0)",
                "Reference Channel (Ref Fixed at t=0)",
            ]
        )
        if self.display_mode == "reference_channel":
            self.display_mode_combo.setCurrentIndex(1)
        self.display_mode_combo.currentTextChanged.connect(self.update_display_mode)
        channel_layout.addRow("Display Mode:", self.display_mode_combo)

        channel_group.setLayout(channel_layout)
        channel_group.setSizePolicy(
            QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum
        )
        layout.addWidget(channel_group)

        # Hardware Timing Parameters
        timing_group = QGroupBox("Hardware Timing Parameters (ns)")
        timing_layout = QFormLayout()
        timing_layout.setFieldGrowthPolicy(
            QFormLayout.FieldGrowthPolicy.FieldsStayAtSizeHint
        )
        timing_layout.setVerticalSpacing(6)
        timing_layout.setHorizontalSpacing(8)

        self.ft_bp_delay_spin = QDoubleSpinBox()
        self.ft_bp_delay_spin.setRange(0, 1000)
        self.ft_bp_delay_spin.setValue(
            self.hardware_params["fast_trig_backplane_delay"]
        )
        self.ft_bp_delay_spin.setSuffix(" ns")
        self.ft_bp_delay_spin.valueChanged.connect(self.update_timing_params)
        timing_layout.addRow("FT BP Delay:", self.ft_bp_delay_spin)

        self.ft_bp_len_spin = QDoubleSpinBox()
        self.ft_bp_len_spin.setRange(10, 10000)
        self.ft_bp_len_spin.setValue(self.hardware_params["fast_trig_backplane_len"])
        self.ft_bp_len_spin.setSuffix(" ns")
        self.ft_bp_len_spin.valueChanged.connect(self.update_timing_params)
        timing_layout.addRow("FT BP Length:", self.ft_bp_len_spin)

        self.chan_stretch_spin = QDoubleSpinBox()
        self.chan_stretch_spin.setRange(10, 10000)
        self.chan_stretch_spin.setValue(self.hardware_params["chan_trig_stretch"])
        self.chan_stretch_spin.setSuffix(" ns")
        self.chan_stretch_spin.valueChanged.connect(self.update_timing_params)
        timing_layout.addRow("Chan Trig Stretch:", self.chan_stretch_spin)

        self.ext_delay_spin = QDoubleSpinBox()
        self.ext_delay_spin.setRange(0, 10000)
        self.ext_delay_spin.setValue(self.hardware_params["external_delay_len"])
        self.ext_delay_spin.setSuffix(" ns")
        self.ext_delay_spin.valueChanged.connect(self.update_timing_params)
        timing_layout.addRow("External Delay:", self.ext_delay_spin)

        self.apply_target_combo = QComboBox()
        self.apply_target_combo.addItems(
            ["Both Channels", "Channel A Only", "Channel B Only"]
        )
        timing_layout.addRow("Apply to:", self.apply_target_combo)

        apply_hw_btn = QPushButton("Apply to Hardware")
        apply_hw_btn.clicked.connect(self.apply_timing_to_hardware)
        timing_layout.addRow(apply_hw_btn)

        timing_group.setLayout(timing_layout)
        timing_group.setSizePolicy(
            QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum
        )
        layout.addWidget(timing_group)

        # Info display
        info_group = QGroupBox("Current Settings")
        info_layout = QVBoxLayout()
        self.params_label = QLabel("")
        self.params_label.setWordWrap(True)
        self.params_label.setStyleSheet("QLabel { font-size: 9pt; padding: 5px; }")
        self.update_params_display()
        info_layout.addWidget(self.params_label)
        info_group.setLayout(info_layout)
        # may grow, since its text needs more lines in a narrow panel
        info_group.setSizePolicy(
            QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred
        )
        layout.addWidget(info_group)

        layout.addStretch()

        widget.setLayout(layout)
        self.controls_widget = widget
        return widget

    def on_tab_activated(self):
        # The owning TracesPlotter knows whether data is coming in (live
        # acquisition or replay); its flag is cleared before the sidebar is
        # restored on stop, unlike the app's is_acquiring.
        plotter = self.parent()
        while plotter and not hasattr(plotter, "live_updates_active"):
            plotter = plotter.parent()

        if plotter is not None and plotter.live_updates_active:
            if not self.update_timer.isActive():
                # Use remote desktop detection for timer interval
                is_remote_desktop = (
                    os.environ.get("NXSESSIONID") is not None
                    or "nomachine" in os.environ.get("NX_CLIENT", "").lower()
                )
                interval = 200 if is_remote_desktop else 100
                self.update_timer.start(interval)
                print(
                    f"CoincidenceLogicTab: Resumed compute-intensive timer updates ({interval}ms)"
                )
        else:
            print("CoincidenceLogicTab: Not starting timer - acquisition not active")

        controls = self.create_coincidence_controls_widget()
        self.request_controls_widget.emit(controls)
        print("CoincidenceLogicTab: Requested custom controls widget for right panel")

    def on_tab_deactivated(self):
        # pause computations when tab is not visible to save CPU
        if self.update_timer.isActive():
            self.update_timer.stop()
            print(
                "CoincidenceLogicTab: Paused compute-intensive timer updates to save CPU"
            )

        self.request_controls_widget.emit(None)  # None = restore default
        print("CoincidenceLogicTab: Requested restore default controls")

    def create_histogram_controls(self):
        group = QGroupBox("Histogram Persistence (Shows Timing Jitter)")
        layout = QHBoxLayout()

        self.hist_enable_cb = QCheckBox("Show Histograms")
        self.hist_enable_cb.setChecked(True)
        self.hist_enable_cb.toggled.connect(self.toggle_histograms)
        layout.addWidget(self.hist_enable_cb)

        self.hist_normalize_cb = QCheckBox("Normalize")
        self.hist_normalize_cb.setChecked(False)
        self.hist_normalize_cb.toggled.connect(self.toggle_normalize)
        layout.addWidget(self.hist_normalize_cb)

        layout.addWidget(QLabel("Alpha:"))
        self.hist_alpha_spin = QDoubleSpinBox()
        self.hist_alpha_spin.setRange(0.1, 0.9)
        self.hist_alpha_spin.setValue(0.3)
        self.hist_alpha_spin.setSingleStep(0.1)
        self.hist_alpha_spin.valueChanged.connect(self.update_histogram_alpha)
        layout.addWidget(self.hist_alpha_spin)

        clear_hist_btn = QPushButton("Clear Histograms")
        clear_hist_btn.clicked.connect(self.clear_histograms)
        layout.addWidget(clear_hist_btn)

        # Auto-scale controls
        layout.addWidget(QLabel("Auto:"))
        self.auto_scale_cb = QCheckBox("Scale")
        self.auto_scale_cb.setChecked(True)
        self.auto_scale_cb.toggled.connect(self.toggle_auto_scale)
        layout.addWidget(self.auto_scale_cb)

        layout.addStretch()

        # in its own row: the text is too long to fit next to the controls
        self.hist_stats_label = QLabel("Events: 0")
        rows = QVBoxLayout()
        rows.addLayout(layout)
        rows.addWidget(self.hist_stats_label)

        group.setLayout(rows)
        group.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        return group

    def create_binary_visualization(self):
        group = QGroupBox("PIXIE-16 Coincidence Logic Chain")
        layout = QVBoxLayout()

        self.binary_plot = pg.PlotWidget()
        self.binary_plot.setLabel("left", "Logic Signals")
        self.binary_plot.setLabel("bottom", "Time (ns)")
        self.binary_plot.setTitle(f"Ch{self.channel_a} (A) vs Ch{self.channel_b} (B)")
        self.binary_plot.setBackground("w")
        self.binary_plot.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        self.binary_plot.setMinimumHeight(200)
        self.binary_plot.getViewBox().sigRangeChangedManually.connect(
            self._on_user_zoom
        )

        layout.addWidget(self.binary_plot, 1)

        self.status_label = QLabel("Ready - Waiting for events...")
        layout.addWidget(self.status_label)

        group.setLayout(layout)
        return group

    def setup_plot(self):
        """Create all plot items once. Data is updated via setData() — never cleared."""
        try:
            # Remove anything left over
            self.binary_plot.clear()
            self.reference_lines.clear()
            self.trace_items.clear()
            self._histogram_fill_items.clear()

            self.binary_plot.showGrid(True, True, alpha=0.3)

            y_ticks = [
                [
                    (11, "Local Fast Trig A"),
                    (10, "Local Fast Trig BP A"),
                    (9, "Local Fast Trig B"),
                    (8, "Local Fast Trig BP B"),
                    (7, "ChanTrig A (A AND B)"),
                    (6, "Chan Valid Trig A"),
                    (5, "Local FT Proc A"),
                    (3.5, "Valid Trig Proc A"),
                    (3, "Chan Valid Trig B"),
                    (2, "Local FT Proc B"),
                    (1, "Valid Trig Proc B"),
                ],
                [],
            ]

            left_axis = self.binary_plot.getAxis("left")
            left_axis.setTicks(y_ticks)
            left_axis.setStyle(tickTextOffset=10)
            left_axis.setWidth(200)

            self.binary_plot.setLabel("left", "")
            self.binary_plot.setLabel("bottom", "Time (ns)")

            for y_pos in [7.5, 5.5, 2.5]:
                ref_line = pg.InfiniteLine(
                    pos=y_pos,
                    angle=0,
                    pen=pg.mkPen(
                        color="gray", width=1, style=pg.QtCore.Qt.PenStyle.DotLine
                    ),
                )
                self.binary_plot.addItem(ref_line)
                self.reference_lines.append(ref_line)

            time_line = pg.InfiniteLine(
                pos=0,
                angle=90,
                pen=pg.mkPen(
                    color="darkred", width=2, style=pg.QtCore.Qt.PenStyle.DotLine
                ),
            )
            self.binary_plot.addItem(time_line)
            self.reference_lines.append(time_line)

            # Pre-create a PlotDataItem for every (channel, step) combination.
            # They start empty. update_visualization uses setData() to fill them.
            for ch_id, steps in [("A", self._STEPS_A), ("B", self._STEPS_B)]:
                for step in steps:
                    color = self._COLORS[step]
                    item = self.binary_plot.plot(
                        [], [], pen=pg.mkPen(color=color, width=2.5)
                    )
                    self.trace_items[(ch_id, step)] = item

            # Lock Y axis to the fixed logic-signal range (never changes).
            # Disable auto-range so setData() doesn't shift the view.
            self.binary_plot.disableAutoRange()
            self.binary_plot.setYRange(0, 12.5, padding=0)

        except Exception as e:
            print(f"ERROR in setup_plot: {e}")
            import traceback

            traceback.print_exc()

    def set_coincidence_mode(self, enabled):
        self.coincidence_mode = enabled
        print(f"CoincidenceLogicTab: coincidence_mode set to {enabled}")

    def clear_plot_safely(self):
        """Reset all trace data to empty. Rebuilds plot items via setup_plot."""
        self.setup_plot()

    def create_control_buttons(self):
        layout = QHBoxLayout()

        layout.addStretch()

        save_btn = QPushButton("Save Settings")
        save_btn.clicked.connect(self.save_settings)
        layout.addWidget(save_btn)

        export_btn = QPushButton("Export Timing")
        export_btn.clicked.connect(self.export_timing_data)
        layout.addWidget(export_btn)

        return layout

    def update_channel_a(self):
        self.channel_a = self.channels[self.ch_a_combo.currentIndex()]
        self._channels_changed()

    def update_channel_b(self):
        self.channel_b = self.channels[self.ch_b_combo.currentIndex()]
        self._channels_changed()

    def _channels_changed(self):
        self._reset_results()
        self.clear_plot_safely()
        self.binary_plot.setTitle(f"Ch{self.channel_a} (A) vs Ch{self.channel_b} (B)")
        self.update_params_display()

    def update_reference_channel(self):
        idx = self.ref_channel_combo.currentIndex()
        self.reference_channel_id = "A" if idx == 0 else "B"
        self._reset_results()
        self.clear_plot_safely()
        print(
            f"Reference channel changed to: {self.reference_channel_id} "
            f"(Ch{self.channel_a if self.reference_channel_id == 'A' else self.channel_b})"
        )

    def update_display_mode(self):
        mode_text = self.display_mode_combo.currentText()
        if "Trigger-Aligned" in mode_text:
            self.display_mode = "trigger_aligned"
        elif "Reference Channel" in mode_text:
            self.display_mode = "reference_channel"

        self._reset_results()
        self.clear_plot_safely()
        print(f"Display mode changed to: {self.display_mode}")

    def update_timing_params(self):
        """Update internal parameters from spinboxes.

        The results so far used the old values and are removed.
        """
        self.hardware_params.update(
            {
                "fast_trig_backplane_delay": self.ft_bp_delay_spin.value(),
                "fast_trig_backplane_len": self.ft_bp_len_spin.value(),
                "chan_trig_stretch": self.chan_stretch_spin.value(),
                "external_delay_len": self.ext_delay_spin.value(),
            }
        )
        self._reset_results()
        self.update_params_display()

    def apply_timing_to_hardware(self):
        if not self.hardware_manager:
            QMessageBox.warning(self, "No Hardware", "Hardware manager not available")
            return

        try:
            # Convert ns to appropriate units
            bp_delay_us = self.hardware_params["fast_trig_backplane_delay"] / 1000.0
            bp_len_us = self.hardware_params["fast_trig_backplane_len"] / 1000.0
            chan_stretch_us = self.hardware_params["chan_trig_stretch"] / 1000.0
            ext_delay_us = self.hardware_params["external_delay_len"] / 1000.0

            # Determine target channels based on selection
            apply_selection = self.apply_target_combo.currentText()
            if apply_selection == "Both Channels":
                target_channels = [self.channel_a, self.channel_b]
                message_channels = f"Ch{self.channel_a} and Ch{self.channel_b}"
            elif apply_selection == "Channel A Only":
                target_channels = [self.channel_a]
                message_channels = f"Ch{self.channel_a} only"
            elif apply_selection == "Channel B Only":
                target_channels = [self.channel_b]
                message_channels = f"Ch{self.channel_b} only"
            else:
                target_channels = [self.channel_a, self.channel_b]  # fallback
                message_channels = f"Ch{self.channel_a} and Ch{self.channel_b}"

            # Emit parameter changes for selected channels
            for channel in target_channels:
                self.parameter_changed.emit("FtrigoutDelay", bp_delay_us, 0, channel)
                self.parameter_changed.emit("FASTTRIGBACKLEN", bp_len_us, 0, channel)
                self.parameter_changed.emit(
                    "ChanTrigStretch", chan_stretch_us, 0, channel
                )
                self.parameter_changed.emit("ExternDelayLen", ext_delay_us, 0, channel)

            # Refresh the display to show updated hardware values
            self.update_params_display()

            QMessageBox.information(
                self,
                "Parameters Applied",
                f"Timing parameters applied to {message_channels}",
            )

        except Exception as e:
            QMessageBox.critical(self, "Error", f"Failed to apply parameters: {e}")

    def toggle_histograms(self, enabled):
        self.show_histograms = enabled

    def toggle_normalize(self, enabled):
        self.histogram_normalize = enabled

    def update_histogram_alpha(self, value):
        self.histogram_alpha = value

    def toggle_auto_scale(self, enabled):
        self.auto_scale = enabled
        if enabled:
            self.binary_plot.autoRange()

    def _on_user_zoom(self, _mask):
        """Called when the user manually zooms/pans. Disables auto-scale."""
        if self.auto_scale:
            self.auto_scale = False
            self.auto_scale_cb.setChecked(False)

    def clear_histograms(self):
        self._reset_results()
        print("Histograms and validation statistics cleared")

    def add_event_with_trace(self, event, trace_data):
        if not hasattr(event, "timestamp") or not hasattr(event, "channel"):
            return

        try:
            self._data_dirty = True
            self.event_buffer.append((event, trace_data))

            # only while the tab is shown
            if not self.update_timer.isActive():
                return

            if event.channel == self.channel_a:
                self._add_triggered_event("A", event, trace_data)
            if event.channel == self.channel_b:
                self._add_triggered_event("B", event, trace_data)

        except Exception as e:
            print(f"ERROR in add_event_with_trace: {e}")

    def _add_triggered_event(self, channel_id, event, trace_data):
        """Calculate the logic for a new event, and for its partner.

        The first event of a coincidence was already shown without one when
        the second event arrives, so its signals are replaced.
        """
        trigger_index = self._find_trigger(trace_data)
        if trigger_index is None:
            # skip the event, so that channels without a signal do not
            # accumulate empty data
            return

        # an integer of numpy could be unsigned: differences would wrap around
        timestamp = event.timestamp
        if isinstance(timestamp, np.integer):
            timestamp = int(timestamp)

        new = TriggeredEvent(timestamp, len(trace_data), trigger_index)
        partner_id = "B" if channel_id == "A" else "A"
        partner = self._last_event[partner_id]
        if self.channel_a == self.channel_b or not self._in_coincidence(new, partner):
            partner = None

        new.results = self.compute_binary_logic(channel_id, new, partner)
        self.binary_data.add_channel_data(channel_id, new.results)
        self._last_event[channel_id] = new
        self.validation_stats[channel_id]["total_events"] += 1
        if channel_id == "A":
            self.ch_a_event_count += 1
        else:
            self.ch_b_event_count += 1

        if partner is None:
            return

        self._count_coincident_event(channel_id, new)
        if not partner.coincident:
            old = partner.results
            partner.results = self.compute_binary_logic(partner_id, partner, new)
            self.binary_data.replace_channel_data(partner_id, old, partner.results)
            self._count_coincident_event(partner_id, partner)

        if channel_id == "A":
            self._add_coincidence(new, partner)
        else:
            self._add_coincidence(partner, new)

    def _in_coincidence(self, event, other):
        """Do the stretched triggers of the two events overlap?

        Both are delayed by the same time, so that only their length matters.
        """
        if other is None:
            return False
        difference = abs(event.timestamp - other.timestamp)
        return difference < self.hardware_params["fast_trig_backplane_len"]

    @staticmethod
    def _is_validated(results):
        return bool(results["validated_trig_for_processing"].any())

    def _count_coincident_event(self, channel_id, event):
        event.coincident = True
        stats = self.validation_stats[channel_id]
        stats["coincident"] += 1
        if self._is_validated(event.results):
            stats["validated"] += 1

    def _add_coincidence(self, a, b):
        self.coincidence_count += 1
        self.coincidence_events.append(
            {
                "channel_a": self.channel_a,
                "timestamp_a": a.timestamp,
                "validated_a": self._is_validated(a.results),
                "channel_b": self.channel_b,
                "timestamp_b": b.timestamp,
                "validated_b": self._is_validated(b.results),
                "time_difference_ns": b.timestamp - a.timestamp,
            }
        )

    def _find_trigger(self, raw_trace):
        """The first sample at which the fast filter crosses the threshold, or None."""
        if len(raw_trace) < 20:
            return None
        raw_trace = np.asarray(raw_trace, dtype=np.uint16)

        # the fast filter crosses FastThresh/FastLength, which is
        # 5 * TRIGGER_THRESHOLD (fast_threshold)
        threshold = 5 * self.hardware_params.get("fast_threshold", 100)
        fast_L_us = self.hardware_params.get("fast_L", 2) * 0.01
        fast_G_us = self.hardware_params.get("fast_G", 2) * 0.01
        try:
            # aligned with the trace (NaN where it cannot be calculated)
            fast_filter = calculate_filter(
                raw_trace[np.newaxis, :], L=fast_L_us, G=fast_G_us, filter_range=0
            )[0]
        except Exception:
            return None  # for example a trace that is too short for the filter

        trigger_indices = np.where(fast_filter > threshold)[0]
        if len(trigger_indices) == 0:
            return None
        return int(trigger_indices[0])

    def compute_binary_logic(self, channel_id, event, partner=None):
        """The signals of the trigger logic for one event.

        Follows sections 3.3.11.4 and 7 of the Pixie-16 manual: the fast
        trigger of each channel is delayed and stretched, and the overlap
        of both is the coincidence. It opens the validation window of the
        channel. The event is recorded if its own fast trigger, delayed by
        the external delay, falls into this window.

        `partner` is the event of the other channel, if there is a
        coincidence.
        """
        bp_delay = self.hardware_params["fast_trig_backplane_delay"]
        bp_len = self.hardware_params["fast_trig_backplane_len"]
        stretch = self.hardware_params["chan_trig_stretch"]
        external_delay = self.hardware_params["external_delay_len"]
        period = self.sampling_period_ns

        # The trigger is at t=0. With a reference channel, the other channel
        # is shifted by the time difference to it.
        start = -TRIGGER_SAMPLE * period
        if (
            partner is not None
            and self.display_mode == "reference_channel"
            and channel_id != self.reference_channel_id
        ):
            start += event.timestamp - partner.timestamp

        trigger = start + event.trigger_index * period

        # the logic can take longer than the trace
        last_signal = trigger + max(
            bp_delay + bp_len + COINCIDENCE_DELAY_NS + stretch,
            external_delay + PULSE_NS,
        )
        samples = max(event.trace_length, int((last_signal - start) / period) + 25)
        time_axis = start + np.arange(samples) * period

        def signal(begin, length):
            first, last = np.searchsorted(time_axis, [begin, begin + length])
            result = np.zeros(samples, dtype=np.int8)
            result[first:last] = 1
            return result

        results = {
            "local_fast_trigger": signal(trigger, PULSE_NS),
            "fast_trigger_bp": signal(trigger + bp_delay, bp_len),
            "time_axis": time_axis,
        }
        if partner is None:
            for step in self._STEPS_A[2:]:
                results[step] = np.zeros(samples, dtype=np.int8)
            return results

        # the overlap starts with the later one of the two triggers
        later = max(0, partner.timestamp - event.timestamp)
        coincidence = trigger + bp_delay + later + COINCIDENCE_DELAY_NS
        window = signal(coincidence, stretch)
        delayed_trigger = signal(trigger + external_delay, PULSE_NS)
        results["chan_trig"] = signal(coincidence, PULSE_NS)
        results["chan_validation_trig"] = window
        results["local_fast_for_processing"] = delayed_trigger
        results["validated_trig_for_processing"] = window & delayed_trigger
        return results

    # Shared constants for all visualization modes
    _COLORS = {
        "local_fast_trigger": "#FF0000",
        "fast_trigger_bp": "#FF6600",
        "chan_trig": "#FFAA00",
        "chan_validation_trig": "#00AA00",
        "local_fast_for_processing": "#0066FF",
        "validated_trig_for_processing": "#AA00FF",
    }
    _Y_OFFSETS = {
        ("A", "local_fast_trigger"): 11,
        ("A", "fast_trigger_bp"): 10,
        ("B", "local_fast_trigger"): 9,
        ("B", "fast_trigger_bp"): 8,
        ("A", "chan_trig"): 7,
        ("A", "chan_validation_trig"): 6,
        ("A", "local_fast_for_processing"): 5,
        ("A", "validated_trig_for_processing"): 3.5,
        ("B", "chan_validation_trig"): 3,
        ("B", "local_fast_for_processing"): 2,
        ("B", "validated_trig_for_processing"): 1,
    }
    _STEPS_A = [
        "local_fast_trigger",
        "fast_trigger_bp",
        "chan_trig",
        "chan_validation_trig",
        "local_fast_for_processing",
        "validated_trig_for_processing",
    ]
    _STEPS_B = [
        "local_fast_trigger",
        "fast_trigger_bp",
        "chan_validation_trig",
        "local_fast_for_processing",
        "validated_trig_for_processing",
    ]

    def update_visualization(self):
        """Update plot data via setData() on pre-created items. Never clears."""
        try:
            # Skip redraw if no new data arrived since last update — prevents
            # the display from flashing when a channel has no coincidence events.
            if not self._data_dirty:
                return
            self._data_dirty = False

            data = self.binary_data.get_latest_data()

            has_ch_a = data["ch_a"]["local_fast_trigger"] is not None
            has_ch_b = data["ch_b"]["local_fast_trigger"] is not None

            if not has_ch_a and not has_ch_b:
                elapsed = time.time() - self.last_update_time
                if elapsed > 2.0:
                    self.status_label.setText(
                        f"Waiting for coincidence\u2026 Ch{self.channel_a}(A) Ch{self.channel_b}(B)"
                    )
                    self.last_update_time = time.time()
                return

            for step in self._STEPS_A:
                self._update_trace(
                    "A", step, data["ch_a"][step], data["ch_a_time_axis"]
                )
            for step in self._STEPS_B:
                self._update_trace(
                    "B", step, data["ch_b"][step], data["ch_b_time_axis"]
                )

            # One-shot x-range fit after all setData() calls.
            if self.auto_scale:
                x_min, x_max = self.binary_plot.getViewBox().childrenBounds()[0]
                if x_min is not None and x_max is not None:
                    padding = (x_max - x_min) * 0.05 or 1
                    self.binary_plot.setXRange(x_min - padding, x_max + padding)

            self.plot_histograms()
            self._update_status_labels()
            self.last_update_time = time.time()

        except Exception as e:
            print(f"ERROR update_visualization: {e}")
            import traceback

            traceback.print_exc()

    def _update_status_labels(self):
        self.status_label.setText(
            f"Ch{self.channel_a}(A):{self.ch_a_event_count} | "
            f"Ch{self.channel_b}(B):{self.ch_b_event_count} | "
            f"Coinc:{self.coincidence_count} | "
            f"{time.strftime('%H:%M:%S')}"
        )

        self.hist_stats_label.setText(
            " | ".join(self._stats_text(channel_id) for channel_id in ("A", "B"))
        )

    def _stats_text(self, channel_id):
        stats = self.validation_stats[channel_id]
        coincident = 100 * stats["coincident"] / max(1, stats["total_events"])
        validated = 100 * stats["validated"] / max(1, stats["total_events"])
        return (
            f"{channel_id}: {stats['total_events']} events, "
            f"{coincident:.0f}% in coincidence, {validated:.0f}% validated"
        )

    def plot_histograms(self):
        """Update histogram overlays on the binary plot."""
        try:
            # Remove old histogram fill items
            for item in self._histogram_fill_items:
                self.binary_plot.removeItem(item)
            self._histogram_fill_items.clear()

            if not self.show_histograms:
                return

            hist_a, _ = self.binary_data.get_histogram_data(
                "A", self.histogram_normalize
            )
            hist_b, _ = self.binary_data.get_histogram_data(
                "B", self.histogram_normalize
            )

            if not hist_a and not hist_b:
                return

            for channel_id, histograms in [("A", hist_a), ("B", hist_b)]:
                if not histograms:
                    continue

                for step, (bin_centers, hist_data) in histograms.items():
                    if hist_data is None or len(hist_data) == 0:
                        continue
                    if np.sum(hist_data) == 0:
                        continue

                    y_offset = self._Y_OFFSETS.get((channel_id, step))
                    if y_offset is None:
                        continue

                    max_val = np.max(hist_data)
                    if max_val > 0:
                        normalized_hist = (hist_data / max_val) * 0.8
                    else:
                        normalized_hist = hist_data

                    y_bottom = np.full_like(bin_centers, y_offset)
                    y_top = y_bottom + normalized_hist

                    alpha = int(self.histogram_alpha * 255)
                    fill_item = pg.FillBetweenItem(
                        pg.PlotDataItem(bin_centers, y_bottom),
                        pg.PlotDataItem(bin_centers, y_top),
                        brush=pg.mkBrush(128, 128, 128, alpha),
                    )
                    self.binary_plot.addItem(fill_item)
                    self._histogram_fill_items.append(fill_item)

        except Exception:
            pass

    def _build_step_data(self, binary_data, time_axis, y_offset):
        """Convert binary signal + time axis into step-plot x,y arrays."""
        n = min(len(binary_data), len(time_axis))
        binary_data = binary_data[:n]
        time_axis = time_axis[:n]

        step_x = np.repeat(time_axis, 2)
        vals = binary_data.astype(np.float64)
        step_y = np.empty(2 * n)
        step_y[0] = y_offset + vals[0]
        step_y[1] = y_offset + vals[0]
        step_y[2::2] = y_offset + vals[:-1]
        step_y[3::2] = y_offset + vals[1:]
        return step_x, step_y

    def _update_trace(self, ch_id, step, binary_data, time_axis):
        """Update a pre-created PlotDataItem with new data via setData()."""
        item = self.trace_items.get((ch_id, step))
        if item is None:
            return
        yo = self._Y_OFFSETS.get((ch_id, step))
        if yo is None:
            return
        if (
            binary_data is None
            or time_axis is None
            or not isinstance(binary_data, np.ndarray)
            or len(binary_data) == 0
        ):
            item.setData([], [])
            return
        step_x, step_y = self._build_step_data(binary_data, time_axis, yo)
        item.setData(step_x, step_y)

    @staticmethod
    def _timing_text(params):
        """The timing parameters of a channel (given in us) as text in ns."""

        def ns(*names):
            # one parameter has different names in the SDK and in settings files
            for name in names:
                if name in params:
                    return f"{params[name] * 1000:.0f}ns"
            return "unknown"

        return (
            f"BP Delay: {ns('FtrigoutDelay')}, "
            f"BP Len: {ns('FASTTRIGBACKLEN', 'FastTrigBackLen')}, "
            f"Stretch: {ns('ChanTrigStretch')}, "
            f"Ext Delay: {ns('ExternDelayLen')}"
        )

    def update_params_display(self):
        # Get hardware settings for both channels if hardware manager is available
        ch_a_settings = "No data"
        ch_b_settings = "No data"

        if self.hardware_manager:
            try:
                # Channel A settings
                params_a = self.hardware_manager.get_all_parameters(0, self.channel_a)
                if params_a:
                    ch_a_settings = self._timing_text(params_a)

                # Channel B settings
                params_b = self.hardware_manager.get_all_parameters(0, self.channel_b)
                if params_b:
                    ch_b_settings = self._timing_text(params_b)
            except Exception:
                ch_a_settings = "Error reading"
                ch_b_settings = "Error reading"

        params_text = (
            f"<b>Channel A (Ch{self.channel_a}):</b><br>"
            f"<small>{ch_a_settings}</small><br><br>"
            f"<b>Channel B (Ch{self.channel_b}):</b><br>"
            f"<small>{ch_b_settings}</small><br><br>"
            f"<b>Software Settings:</b><br>"
            f"<small>BP Delay: {self.hardware_params['fast_trig_backplane_delay']:.0f}ns, "
            f"BP Len: {self.hardware_params['fast_trig_backplane_len']:.0f}ns, "
            f"Stretch: {self.hardware_params['chan_trig_stretch']:.0f}ns, "
            f"Ext Delay: {self.hardware_params['external_delay_len']:.0f}ns</small>"
        )
        if self.params_label is not None:
            self.params_label.setText(params_text)

    def clear_data(self):
        try:
            self.event_buffer.clear()
            self._reset_results()

            self.clear_plot_safely()

            self.status_label.setText("Data cleared")

        except Exception as e:
            print(f"Error clearing data: {e}")

    def save_settings(self):
        settings = {
            "channel_a": self.channel_a,
            "channel_b": self.channel_b,
            "hardware_params": self.hardware_params,
            "show_histograms": self.show_histograms,
            "histogram_normalize": self.histogram_normalize,
            "histogram_alpha": self.histogram_alpha,
            "timestamp": time.time(),
        }

        try:
            # Get unified data directory path
            from .data_manager import find_data_storage_manager

            data_manager = find_data_storage_manager(self)
            settings_path = data_manager.get_save_path(
                "sessions", "coincidence_logic_settings.json"
            )

            with open(settings_path, "w") as f:
                json.dump(settings, f, indent=2)
            QMessageBox.information(self, "Settings Saved", f"Saved to {settings_path}")
        except Exception as e:
            QMessageBox.critical(self, "Save Failed", f"Error: {e}")

    def export_timing_data(self):
        if not self.coincidence_events:
            QMessageBox.warning(self, "No Data", "No coincidence data to export.")
            return

        try:
            export_data = list(self.coincidence_events)

            # Get unified data directory path
            from .data_manager import find_data_storage_manager

            data_manager = find_data_storage_manager(self)
            export_path = data_manager.get_save_path(
                "exports", f"timing_data_{int(time.time())}.csv"
            )

            with open(export_path, "w", newline="") as csvfile:
                writer = csv.DictWriter(csvfile, fieldnames=export_data[0].keys())
                writer.writeheader()
                writer.writerows(export_data)

            QMessageBox.information(
                self,
                "Export Complete",
                f"Exported {len(export_data)} coincidences to {export_path}",
            )
        except Exception as e:
            QMessageBox.critical(self, "Export Failed", f"Error: {e}")

    def get_coincidence_statistics(self):
        stats = {
            "total_coincidences": len(self.coincidence_events),
            "events_in_buffer": len(self.event_buffer),
            "channel_a": self.channel_a,
            "channel_b": self.channel_b,
            "ch_a_events": self.ch_a_event_count,
            "ch_b_events": self.ch_b_event_count,
            "coincidences_detected": self.coincidence_count,
        }

        return stats

    def set_hardware_params(self, params):
        self.hardware_params.update(params)
        self.update_params_display()

    def set_channels(self, channels):
        old_channels = self.channels
        self.channels = channels

        if self.channel_a not in self.channels:
            self.channel_a = self.channels[0] if self.channels else 0
        if self.channel_b not in self.channels:
            self.channel_b = (
                self.channels[1] if len(self.channels) > 1 else self.channel_a
            )

        # Recreate controls widget with new channels
        if hasattr(self, "controls_widget") and self.controls_widget:
            self.controls_widget.setParent(None)
            self.controls_widget = None
            self.params_label = None

        if old_channels != self.channels:
            self._reset_results()

        self.update_params_display()

    def closeEvent(self, event):
        try:
            print("Closing PIXIE-16 binary logic tab...")

            if self.update_timer.isActive():
                self.update_timer.stop()

            self.binary_data.clear()
            self.event_buffer.clear()
            self.coincidence_events.clear()

            self.clear_plot_safely()

            print(
                f"Closed - A:{self.ch_a_event_count} B:{self.ch_b_event_count} Coinc:{self.coincidence_count}"
            )

        except Exception as e:
            print(f"Error during close: {e}")
        finally:
            event.accept()
