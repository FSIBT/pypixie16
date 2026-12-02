import copy
from enum import Enum
import datetime
import time

from PyQt6.QtWidgets import (
    QWidget,
    QCheckBox,
    QLabel,
    QVBoxLayout,
    QHeaderView,
    QHBoxLayout,
    QGroupBox,
    QSizePolicy,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QComboBox,
    QLineEdit,
    QStyle,
    QProgressBar,
    QMessageBox,
)
from PyQt6 import QtCore, QtGui
from PyQt6.QtCore import pyqtSignal as Signal
import pyqtgraph as pg
import psutil


from .. import helper
from .. import pipeline
from ..pipeline import Status

# from ..pipeline.tasks import SetDefaults
from ..config import LocalSettings


class DataAcquisition(QWidget):
    """Main GUI application for PIXIE-16 data acquisition and control.

    Provides a comprehensive interface for configuring, monitoring, and controlling
    PIXIE-16 nuclear physics data acquisition systems. Integrates with the pipeline
    framework for real-time data processing and analysis.

    Features
    --------
    - Real-time module status monitoring
    - Pipeline task management and control
    - Data acquisition start/stop controls
    - System resource monitoring (CPU, memory)
    - Task configuration and parameter adjustment
    - Progress tracking and error reporting

    Parameters
    ----------
    app : QApplication
        The main Qt application instance.
    init_modes : bool
        If True, initializes with dummy data mode for testing.

    Notes
    -----
    When closing the application, ensure self.pipeline.quit() is called
    to properly shutdown all background processes.

    Examples
    --------
    >>> app = QApplication([])
    >>> daq = DataAcquisition(app, init_modes=False)
    >>> daq.show()
    >>> app.exec()
    """

    run_started = Signal()
    run_finished = Signal()
    run_update = Signal(int, int)  # current and max

    def __init__(self, app, init_modes: bool = True):
        super().__init__()

        self.app = app
        self.taskid_to_row = {}
        self.pipeline = pipeline.Pipeline()
        self.app.aboutToQuit.connect(self.pipeline.quit)
        self.local_settings = LocalSettings()
        # subclasses can set their own modes before calling __init__ with
        # init_modes=False
        if init_modes or not hasattr(self, "modes"):
            self.modes = ["DummyData"]
        # set while a run started by start_run is in progress, so that the
        # UI is reset when it finishes or fails
        self._watching_run = False
        self._reported_panic = False

        # durations, see pixie16.helper.parse_runtime
        self.run_time = "1m"
        self.mca_time = "1m"
        self.trace_time = "5"

        self.last_report_time = {}

        self.create_layout()
        self.enable_ui_for_new_run()

        self.start_button.clicked.connect(self.start_run)
        self.stop_button.clicked.connect(self.stop_run)
        self.run_time_input.editingFinished.connect(self.set_runtime)
        self.traces_set_time.editingFinished.connect(self.update_trace_time)
        self.MCA_set_time.editingFinished.connect(self.update_mca_time)

        # Timer to update table and plot
        self.status = None
        self.timer = QtCore.QTimer()
        self.timer.timeout.connect(self.update_status)
        self.timer.start(250)

        # select a default mode
        if init_modes:
            self.on_mode_change(self.settings_modes.currentIndex())

    def parse_runtime(self, time_string: str) -> int:
        """Parse strings like 1h, 1h30m, 90m, 25s or 5.5 into seconds.

        See ``pixie16.helper.parse_runtime``.
        """
        return helper.parse_runtime(time_string)

    def create_layout(self):
        style = self.app.style()

        # Main Layout
        self.layout = QVBoxLayout()

        # Actions Layout: should contain buttons and diagnostics
        self.actions_layout = QVBoxLayout()

        # Run Buttons
        self.run_layout = QHBoxLayout()

        play_icon = style.standardIcon(QStyle.StandardPixmap.SP_MediaPlay)
        self.start_button = QPushButton()
        self.start_button.setIcon(play_icon)
        self.start_button.setIconSize(QtCore.QSize(24, 24))
        self.start_button.setFixedSize(QtCore.QSize(40, 40))
        self.start_button.setToolTip("Play")

        stop_icon = style.standardIcon(QStyle.StandardPixmap.SP_MediaStop)
        self.stop_button = QPushButton()
        self.stop_button.setIcon(stop_icon)
        self.stop_button.setIconSize(QtCore.QSize(24, 24))
        self.stop_button.setFixedSize(QtCore.QSize(40, 40))
        self.stop_button.setToolTip("Stop")

        self.run_time_text = QLabel("Run time (s):")
        self.run_time_input = QLineEdit()
        self.run_time_input.setFixedWidth(100)
        self.run_time_input.setText(f"{self.run_time}")

        self.MCA_set_time_text = QLabel("MCA Time (s):")
        self.MCA_set_time = QLineEdit()
        self.MCA_set_time.setFixedWidth(100)
        self.MCA_set_time.setText(f"{self.mca_time}")

        self.traces_set_time_text = QLabel("Traces Time (s):")
        self.traces_set_time = QLineEdit()
        self.traces_set_time.setFixedWidth(100)
        self.traces_set_time.setText(f"{self.trace_time}")

        # self.help_button = QPushButton("Help")
        self.settings_text = QLabel("Settings Mode:")
        self.settings_modes = QComboBox(self)
        self.settings_modes.addItems(self.modes)
        self.settings_modes.currentIndexChanged.connect(self.on_mode_change)

        self.Pixie_reboot = QPushButton("Reboot Pixie")

        self.add_main_controls()

        self.actions_layout.addLayout(self.run_layout)
        # self.actions_layout.addLayout(self.diagnostics_layout)

        self.layout.addLayout(self.actions_layout)

        # Process Table
        self.task_table = QTableWidget(0, 0)
        self.layout.addWidget(QLabel("Task Status"))
        self.layout.addWidget(self.task_table)

        ordered_keys = [
            "name",
            "status",
            "cpu percent",
            "memory",
            "queue length",
            "activity",
            "Extra Info",
        ]

        self.task_table.setColumnCount(len(ordered_keys))
        self.task_table.setHorizontalHeaderLabels(ordered_keys)

        self.key_to_pos = {k: i for i, k in enumerate(ordered_keys)}
        header = self.task_table.horizontalHeader()
        header.setSectionResizeMode(
            self.key_to_pos["Extra Info"], QHeaderView.ResizeMode.Stretch
        )

        # Plot Area - make overridable
        self.create_plot_area()

        # Run status
        self.status_layout = QHBoxLayout()
        self.task_running = QLabel("Progress")
        self.progress_bar = QProgressBar()
        self.progress_bar.setMinimum(0)
        self.progress_bar.setMaximum(100)
        self.progress_bar.setValue(0)
        self.progress_bar.setMinimumWidth(200)
        self.run_time_progress_text = QLabel("00:00:00")
        self.run_time_left_text = QLabel("00:00:00")

        self.status_layout.addWidget(self.task_running)
        self.status_layout.addWidget(self.progress_bar)
        self.status_layout.addWidget(self.run_time_progress_text)
        self.status_layout.addWidget(self.run_time_left_text)
        self.status_layout.addStretch(1)

        self.layout.addLayout(self.status_layout)

        self.setLayout(self.layout)

    def add_main_controls(self):
        """Add main control widgets to run_layout - override this to customize UI."""
        self.run_layout.addWidget(self.start_button)
        self.run_layout.addWidget(self.stop_button)
        self.run_layout.addWidget(self.run_time_text)
        self.run_layout.addWidget(self.run_time_input)
        self.run_layout.addWidget(self.MCA_set_time_text)
        self.run_layout.addWidget(self.MCA_set_time)
        self.run_layout.addWidget(self.traces_set_time_text)
        self.run_layout.addWidget(self.traces_set_time)
        self.run_layout.addWidget(self.settings_text)
        self.run_layout.addWidget(self.settings_modes)
        self.run_layout.addWidget(self.Pixie_reboot)

        # Add stretch to push everything to the left
        self.run_layout.addStretch()

    def add_extra_buttons(self):
        # self.Pixie_default = QPushButton("Set Pixie default")
        # self.Pixie_default.clicked.connect(self.set_pixie_default)
        # self.diagnostics_layout.addWidget(self.Pixie_default)
        pass

    def set_pixie_default(self):
        """Sets reasonable defaults for all parameters in the pixie16"""
        # defaults_task = SetDefaults(self.pipeline.bind_address)
        # defaults_task.do_work(None)
        pass

    def create_plot_area(self):
        """Create plot area - override this method in subclasses."""
        self.plot_widget = pg.PlotWidget()
        self.plot_widget.setTitle("Neutron rate (n/s)")
        self.cpu_plot = self.plot_widget.plot(pen="g")
        self.cpu_data = []
        self.time_data = []
        self.time = 0
        self.layout.addWidget(self.plot_widget)

    def enable_ui_for_new_run(self):
        self.start_button.setEnabled(True)
        self.stop_button.setEnabled(False)
        self.settings_modes.setEnabled(True)

    def enable_ui_for_stopping_run(self):
        self.start_button.setEnabled(False)
        self.stop_button.setEnabled(True)
        self.settings_modes.setEnabled(False)

    def get_acquisition_sequence(self):
        """Build acquisition sequence based on enabled checkboxes."""
        sequence = []

        try:
            if self.parse_runtime(self.MCA_set_time.text()) > 0:
                sequence.append("mca")
        except ValueError:
            pass

        try:
            if self.parse_runtime(self.traces_set_time.text()) > 0:
                sequence.append("traces")
        except ValueError:
            pass

        # Always add listmode at the end
        sequence.append("listmode")

        return sequence

    def start_run(self):
        """Start run - enhanced to handle acquisition sequence."""
        # Build the acquisition sequence
        sequence = self.get_acquisition_sequence()
        print(f"Starting run with sequence: {sequence}")

        try:
            runtime = self.parse_runtime(self.run_time_input.text())
        except ValueError as e:
            self.error_popup(title="Wrong time format", message=str(e))
            return

        # Create configuration with sequence and timing
        config = {
            "acquisition_sequence": sequence,
            "runtime": runtime,
        }

        # Add timing for enabled acquisitions
        if "mca" in sequence:
            config["mca_time"] = self.parse_runtime(self.MCA_set_time.text())

        if "traces" in sequence:
            config["trace_time"] = self.parse_runtime(self.traces_set_time.text())

        if runtime > 0:
            self.progress_bar.setMaximum(runtime)

        # Configure pipeline with acquisition settings
        self.pipeline.configure(config)

        # Start the pipeline
        self.pipeline.start()
        self._watching_run = True
        self._reported_panic = False
        self.run_started.emit()
        self.enable_ui_for_stopping_run()

    def stop_run(self):
        self._watching_run = False
        self.pipeline.stop()
        self.run_finished.emit()
        self.enable_ui_for_new_run()

    def clear_table(self):
        self.task_table.clearContents()
        self.task_table.setRowCount(0)
        self.taskid_to_row.clear()

    def on_mode_change(self, idx: int):
        # Clear table state
        self.clear_table()

        text = self.modes[idx]
        print(f"selected {text}")
        match text:
            case "DummyData":
                # same order as in a real data acquisition: events are
                # created first, then a single module is picked
                self.pipeline.connect(
                    ["DummyData", "ConvertToEvents", "PickSingleModule"]
                )
            case _:
                print("Should not happen")

        # TODO: recreate

    def error_popup(self, title: str, message: str):
        msg = QMessageBox()
        msg.setIcon(QMessageBox.Icon.Warning)
        msg.setWindowTitle(title)
        msg.setText(message)
        msg.setStandardButtons(QMessageBox.StandardButton.Ok)
        msg.exec()

    def set_runtime(self):
        runtime = self.run_time_input.text()

        try:
            value = self.parse_runtime(runtime)
            self.run_time_input.setText(runtime)
            self.run_time = runtime
        except ValueError as e:
            self.error_popup(title="Wrong time format", message=str(e))
            self.run_time_input.setText(self.run_time)
            return

        if value > 0:
            self.progress_bar.setMaximum(value)
        self.local_settings.runtime = value

    def update_status(self):
        """Get information from processes."""

        messages_processed = 0
        while self.pipeline.poll() and messages_processed < 100:
            messages_processed += 1

        self.check_run_finished()

        now = time.time()

        for t in self.pipeline.tasks_active:
            if t not in self.taskid_to_row:
                row = self.task_table.rowCount()
                self.task_table.insertRow(row)
                self.taskid_to_row[t] = row

        # Update Task table
        for t, status_tmp in self.pipeline.reports.items():
            if t not in self.pipeline.tasks_active:
                continue
            self.status = copy.deepcopy(status_tmp)
            # Check if task is active
            self.last_report_time[t] = now

            extra_info = []
            row = self.taskid_to_row[t]  # Get row once per task

            # Handle 'name' and 'status'
            name_value = self.status.pop("name", t)  # t is the task class name
            name_item = QTableWidgetItem(str(name_value))
            self.task_table.setItem(row, self.key_to_pos["name"], name_item)

            status_item = QTableWidgetItem(
                self.format_value("status", self.status.get("status", "n/a"))
            )
            self.task_table.setItem(row, self.key_to_pos["status"], status_item)

            # Set CPU Percent
            cpu_percent = self.status.pop("cpu", "n/a")
            cpu_item = QTableWidgetItem(self.format_value("cpu percent", cpu_percent))
            self.task_table.setItem(row, self.key_to_pos["cpu percent"], cpu_item)

            # Extract and set Memory (Percentage)
            memory_percent = self.status.pop("memory", 0)
            memory_item = QTableWidgetItem(self.format_value("memory", memory_percent))
            self.task_table.setItem(row, self.key_to_pos["memory"], memory_item)

            # Set Queue Length
            queue_length = self.status.pop("queue", 0)
            queue_item = QTableWidgetItem(
                self.format_value("queue length", queue_length)
            )
            self.task_table.setItem(row, self.key_to_pos["queue length"], queue_item)

            # Activity: time of the task's last heartbeat
            activity_text, color = self.format_value(
                "activity", self.status.get("activity")
            )
            activity_item = QTableWidgetItem(activity_text)
            activity_item.setForeground(QtGui.QColor(color))
            self.task_table.setItem(row, self.key_to_pos["activity"], activity_item)

            # Other keys for "Extra Info" and skip several keys
            for key, val in self.status.items():
                if key in [
                    "status",
                    "ps",
                    "activity",
                    "runtime",
                    "address_push",
                    "address_pull",
                    "is_start",
                    "is_end",
                    "is_final",
                    "task finished",
                ]:
                    if key == "runtime":
                        max_val = self.progress_bar.maximum()
                        self.progress_bar.setValue(int(val))
                        self.run_update.emit(int(val), max_val)
                        formatted = str(datetime.timedelta(seconds=val))
                        self.run_time_progress_text.setText(formatted)
                        formatted = str(datetime.timedelta(seconds=max_val - val))
                        self.run_time_left_text.setText(formatted)
                    continue
                if key.startswith("meta-"):
                    continue

                display_value = self.format_value(key, val)
                extra_info.append(f"{key}={display_value}")

            item = QTableWidgetItem(" ".join(extra_info))
            if extra_info:
                self.task_table.setItem(row, self.key_to_pos["Extra Info"], item)

    def check_run_finished(self):
        """Reset the UI when a run started by ``start_run`` finished or failed.

        Runs started in other ways (e.g. by a subclass with its own
        ``start_run``) are left to the code that started them.
        """
        if not self._watching_run:
            return
        if self.pipeline.status == Status.FINISHED:
            self._watching_run = False
            self.run_finished.emit()
            self.enable_ui_for_new_run()
        elif self.pipeline.status == Status.PANICKING and not self._reported_panic:
            self._reported_panic = True
            self._watching_run = False
            failed = [
                name
                for name, report in self.pipeline.reports.items()
                if report.get("status") == Status.PANICKING
            ]
            # stop the tasks that are still running
            self.pipeline.stop()
            self.enable_ui_for_new_run()
            self.error_popup(
                title="Run failed",
                message=(
                    f"Task(s) {', '.join(failed) or '?'} failed and the run was "
                    "stopped. See the terminal for details."
                ),
            )

    def format_value(self, key, value):
        """Format some table values better or replace with emoji.

        On some system the colors for emojis (e.g. for activity) does not work,
        so we need to explicity set it.
        """
        if isinstance(value, Enum):
            return str(value.value)

        if key == "memory":
            if isinstance(value, float | int):
                for unit in ["B", "kB", "MB", "GB", "TB"]:
                    if value < 1024.0:
                        return f"{value:.1f} {unit}"
                    value /= 1024.0
                return f"{value:.1f} PB"

        if key == "cpu percent":
            if isinstance(value, float | int):
                return f"{value:.1f} %"

        if key == "queue length":
            if isinstance(value, int | float):
                return str(int(value))

        if key == "activity":
            if not isinstance(value, int | float):
                return "⚪", "gray"
            dt = time.time() - value
            if dt <= 5:
                return "🟢", "green"
            elif dt <= 60:
                return "🟡", "yellow"
            else:
                return "⚪", "gray"

        if isinstance(value, float):
            return f"{value:.0g}"

        return str(value)

    def update_trace_time(self):
        """Update trace_time in LocalSettings when traces_set_time QLineEdit is changed."""
        runtime = self.traces_set_time.text()
        try:
            value = self.parse_runtime(runtime)
            self.traces_set_time.setText(runtime)
            self.trace_time = runtime
        except ValueError as e:
            self.error_popup(title="Wrong time format", message=str(e))
            self.traces_set_time.setText(self.trace_time)
            return

        self.local_settings.trace_time = value
        self.local_settings.traces = value > 0

    def update_mca_time(self):
        """Update mca_time in LocalSettings when MCA_set_time QLineEdit is changed."""
        runtime = self.MCA_set_time.text()
        try:
            value = self.parse_runtime(runtime)
            self.MCA_set_time.setText(runtime)
            self.mca_time = runtime
        except ValueError as e:
            self.error_popup(title="Wrong time format", message=str(e))
            self.MCA_set_time.setText(self.mca_time)
            return

        self.local_settings.mca_time = value
        self.local_settings.skip_mca = value <= 0
