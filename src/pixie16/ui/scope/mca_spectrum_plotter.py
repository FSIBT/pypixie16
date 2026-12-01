"""
MCA Spectrum Plotter for PIXIE-16
Displays multi-channel analyzer histograms in real-time
FEATURES:
- Full resolution display (32k+ bins) matching List Mode
- Optional rebinning for performance if needed
- Log y-axis scaling
- Step plots for proper histogram visualization
- Handles data[channel_row, :] format from PIXIE
"""

import logging
import numpy as np
from PyQt6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QGroupBox,
    QLabel,
    QSpinBox,
    QDoubleSpinBox,
    QCheckBox,
    QPushButton,
    QComboBox,
)
from PyQt6.QtCore import QTimer
import pyqtgraph as pg

logger = logging.getLogger(__name__)


class MCASpectrumPlotter(QWidget):
    def __init__(self, channels=None, title="PIXIE-16 MCA Spectra"):
        super().__init__()

        self.channels = channels or [4, 9]  # Channel numbers (not row indices)

        self.display_channels = self.channels.copy()  # Start showing all channels

        # Data storage - keyed by channel number
        self.mca_data = {ch: np.array([]) for ch in self.channels}
        self.bin_counts = {ch: 0 for ch in self.channels}
        self.max_bins_seen = 0

        # Rebinning settings
        self.target_bins = 32768  # Target number of bins for display (full resolution)
        self.rebin_factor = 1  # Will be calculated based on input data

        # Display settings
        self.energy_min = 0
        self.energy_max = 32767  # In full resolution coordinates
        self.log_scale = True  # Default to log scale for MCA data
        self.auto_scale = True

        self.info_bar = None

        # Channel colors
        self.colors = [
            "#1f77b4",
            "#ff7f0e",
            "#2ca02c",
            "#d62728",
            "#9467bd",
            "#8c564b",
            "#e377c2",
            "#7f7f7f",
            "#bcbd22",
            "#17becf",
            "#aec7e8",
            "#ffbb78",
            "#98df8a",
            "#ff9896",
            "#c5b0d5",
            "#c49c94",
        ]

        self.setWindowTitle(title)
        self.init_ui()

        # Update timer
        self.update_timer = QTimer()
        self.update_timer.timeout.connect(self.update_plots)

    def init_ui(self):
        layout = QVBoxLayout()
        layout.setSpacing(5)  # Reduce spacing
        layout.setContentsMargins(5, 5, 5, 5)  # Reduce margins

        # Controls - compact version
        controls = self.create_controls()
        layout.addWidget(controls)

        # Plot area
        self.plot_widget = pg.PlotWidget()
        self.plot_widget.setLabel("left", "Counts (Log Scale)")
        self.plot_widget.setLabel("bottom", "Energy/Channel (Rebinned)")
        self.plot_widget.setTitle("MCA Spectra")
        self.plot_widget.showGrid(True, True, alpha=0.3)
        self.plot_widget.addLegend()

        self.plot_widget.setBackground("w")
        self.plot_widget.getViewBox().sigRangeChangedManually.connect(
            self._on_user_zoom
        )

        # Set log scale by default
        self.plot_widget.setLogMode(False, True)

        layout.addWidget(self.plot_widget)

        # Statistics display - compact version
        self.stats_label = QLabel("Statistics: Waiting for data...")
        self.stats_label.setMaximumHeight(30)  # Limit height
        self.stats_label.setStyleSheet("QLabel { font-size: 11px; padding: 2px; }")
        layout.addWidget(self.stats_label)

        self.setLayout(layout)

        # Initialize plot curves
        self.curves = {}
        for i, channel in enumerate(self.channels):
            color = self.colors[i % len(self.colors)]
            # Use stepMode for proper histogram display
            self.curves[channel] = self.plot_widget.plot(
                pen=pg.mkPen(color=color, width=2),
                name=f"Ch {channel}",
                stepMode=True,  # Or remove stepMode entirely
            )

    def create_controls(self):
        """Create compact control panel"""
        group = QGroupBox("Display Controls")
        group.setMaximumHeight(100)  # Limit height for compactness

        # Use two rows for better space utilization
        main_layout = QVBoxLayout()
        main_layout.setSpacing(3)

        # First row - Binning and range controls
        row1_layout = QHBoxLayout()
        row1_layout.setSpacing(5)

        # Target bins - compact
        row1_layout.addWidget(QLabel("Bins:"))
        self.target_bins_spin = QSpinBox()
        self.target_bins_spin.setRange(500, 65536)  # Allow up to 64k bins
        self.target_bins_spin.setValue(self.target_bins)
        self.target_bins_spin.valueChanged.connect(self.update_target_bins)
        self.target_bins_spin.setMaximumWidth(120)
        row1_layout.addWidget(self.target_bins_spin)

        # Energy range - compact
        row1_layout.addWidget(QLabel("Min:"))
        self.energy_min_spin = QSpinBox()
        self.energy_min_spin.setRange(0, 100000)
        self.energy_min_spin.setValue(0)
        self.energy_min_spin.valueChanged.connect(self.update_energy_range)
        self.energy_min_spin.setMaximumWidth(120)
        row1_layout.addWidget(self.energy_min_spin)

        row1_layout.addWidget(QLabel("Max:"))
        self.energy_max_spin = QSpinBox()
        self.energy_max_spin.setRange(1, 100000)
        self.energy_max_spin.setValue(32767)  # Set to full resolution
        self.energy_max_spin.valueChanged.connect(self.update_energy_range)
        self.energy_max_spin.setMaximumWidth(120)
        row1_layout.addWidget(self.energy_max_spin)

        # Auto-detect button - compact
        self.auto_detect_btn = QPushButton("Auto")
        self.auto_detect_btn.setToolTip("Auto-detect data range")
        self.auto_detect_btn.clicked.connect(self.auto_detect_data_range)
        self.auto_detect_btn.setMaximumWidth(50)
        row1_layout.addWidget(self.auto_detect_btn)

        # Bin info display - compact
        self.bin_info_label = QLabel("Bins: Unknown")
        self.bin_info_label.setStyleSheet("QLabel { font-size: 10px; }")
        row1_layout.addWidget(self.bin_info_label)

        row1_layout.addStretch()

        # Second row - Display options and actions
        row2_layout = QHBoxLayout()
        row2_layout.setSpacing(5)

        # Display options - compact checkboxes
        self.log_scale_cb = QCheckBox("Log")
        self.log_scale_cb.setChecked(True)
        self.log_scale_cb.toggled.connect(self.toggle_log_scale)
        row2_layout.addWidget(self.log_scale_cb)

        self.auto_scale_cb = QCheckBox("Auto Scale")
        self.auto_scale_cb.setChecked(True)
        self.auto_scale_cb.toggled.connect(self.toggle_auto_scale)
        row2_layout.addWidget(self.auto_scale_cb)

        # Clear button - compact
        self.clear_btn = QPushButton("Clear")
        self.clear_btn.clicked.connect(self.clear_data)
        self.clear_btn.setMaximumWidth(60)
        row2_layout.addWidget(self.clear_btn)

        row2_layout.addStretch()

        # Add rows to main layout
        main_layout.addLayout(row1_layout)
        main_layout.addLayout(row2_layout)

        group.setLayout(main_layout)
        return group

    def auto_detect_data_range(self):
        """Auto-detect where the actual data is and set display range"""
        print("Auto-detecting data range...")

        # Find where data actually exists across all channels
        min_data_bin = float("inf")
        max_data_bin = 0
        total_counts = 0

        for channel in self.channels:
            if channel in self.mca_data and len(self.mca_data[channel]) > 0:
                raw_data = self.mca_data[channel]

                # Find non-zero data range in original coordinates
                non_zero_bins = np.where(raw_data > 0)[0]
                if len(non_zero_bins) > 0:
                    # Convert to rebinned coordinates
                    rebin_factor = (
                        len(raw_data) // self.target_bins
                        if len(raw_data) > self.target_bins
                        else 1
                    )

                    min_raw = non_zero_bins[0]
                    max_raw = non_zero_bins[-1]

                    min_rebinned = min_raw // rebin_factor
                    max_rebinned = max_raw // rebin_factor

                    min_data_bin = min(min_data_bin, min_rebinned)
                    max_data_bin = max(max_data_bin, max_rebinned)

                    total_counts += np.sum(raw_data)

                    print(
                        f"Channel {channel}: raw range {min_raw}-{max_raw}, rebinned {min_rebinned}-{max_rebinned}"
                    )

        if min_data_bin != float("inf") and total_counts > 0:
            # Add some padding around the data
            padding = max(50, (max_data_bin - min_data_bin) // 10)

            new_min = max(0, min_data_bin - padding)
            new_max = min(self.target_bins - 1, max_data_bin + padding)

            print(f"Auto-detected range: {new_min} to {new_max} (rebinned coordinates)")
            print(f"Total counts found: {total_counts}")

            # Update the controls
            self.energy_min_spin.setValue(new_min)
            self.energy_max_spin.setValue(new_max)

            # Update info bar if available
            if self.info_bar:
                self.info_bar.setText(
                    f"Auto-detected data range: {new_min}-{new_max} (rebinned), {total_counts:,} counts"
                )
        else:
            print("No data found for auto-detection")
            if self.info_bar:
                self.info_bar.setText("No data found - cannot auto-detect range")

    def update_target_bins(self):
        """Update target bin count for rebinning"""
        self.target_bins = self.target_bins_spin.value()
        # Update energy range controls
        self.energy_max_spin.setMaximum(self.target_bins)
        self.energy_min_spin.setMaximum(self.target_bins - 1)
        if self.energy_max > self.target_bins:
            self.energy_max = self.target_bins - 1
            self.energy_max_spin.setValue(self.energy_max)

    def update_dynamic_ranges(self, num_bins):
        """Update UI ranges based on actual number of bins received"""
        if num_bins > self.max_bins_seen:
            self.max_bins_seen = num_bins
            rebinned_size = min(num_bins, self.target_bins)

            print(f"MCA Plotter: Raw bins: {num_bins}, Rebinned: {rebinned_size}")

            self.bin_info_label.setText(f"Raw: {num_bins}, Display: {rebinned_size}")

    def start_live_updates(self):
        if not self.update_timer.isActive():
            self.update_timer.start(500)
            print("MCA Plotter: Started live updates")

    def stop_live_updates(self):
        if self.update_timer.isActive():
            self.update_timer.stop()
            print("MCA Plotter: Stopped live updates")
            # show the data that arrived after the last timer tick
            try:
                self.update_plots()
            except Exception as e:
                logger.debug(f"Final plot update failed: {e}")

    def update_mca_histogram(self, channel, histogram_data):
        if not isinstance(histogram_data, np.ndarray):
            histogram_data = np.array(histogram_data)

        num_bins = len(histogram_data)

        print(f"MCA Plotter: Received {num_bins} bins for channel {channel}")

        if channel in self.mca_data:
            self.mca_data[channel] = histogram_data.copy()
            self.bin_counts[channel] = num_bins
            self.update_dynamic_ranges(num_bins)
        else:
            print(
                f"MCA Plotter: Channel {channel} not in mca_data keys: {list(self.mca_data.keys())}"
            )

    def update_energy_range(self):
        """Update energy display range"""
        self.energy_min = self.energy_min_spin.value()
        self.energy_max = self.energy_max_spin.value()

        if self.energy_min >= self.energy_max:
            self.energy_max = self.energy_min + 10
            self.energy_max_spin.setValue(self.energy_max)

    def toggle_log_scale(self, enabled):
        """Toggle logarithmic scale"""
        self.log_scale = enabled
        if enabled:
            self.plot_widget.setLogMode(False, True)
            self.plot_widget.setLabel("left", "Counts (Log Scale)")
        else:
            self.plot_widget.setLogMode(False, False)
            self.plot_widget.setLabel("left", "Counts (Linear Scale)")

    def toggle_auto_scale(self, enabled):
        """Toggle auto scaling"""
        self.auto_scale = enabled
        if enabled:
            self.plot_widget.autoRange()

    def _on_user_zoom(self, _mask):
        """Called when the user manually zooms/pans. Disables auto-scale."""
        if self.auto_scale:
            self.auto_scale = False
            self.auto_scale_cb.setChecked(False)

    def clear_data(self):
        """Clear all MCA data"""
        for channel in self.channels:
            self.mca_data[channel] = np.array([])
            self.bin_counts[channel] = 0
        self.update_plots()

    def rebin_data(self, data, target_bins=None):
        """Rebin histogram data to target number of bins"""
        if target_bins is None:
            target_bins = self.target_bins

        original_bins = len(data)
        if original_bins <= target_bins:
            # No rebinning needed
            return data, np.arange(len(data)), 1

        # Calculate rebin factor
        rebin_factor = original_bins // target_bins
        if original_bins % target_bins != 0:
            rebin_factor += 1

        # Trim data to make it evenly divisible
        trimmed_length = (original_bins // rebin_factor) * rebin_factor
        trimmed_data = data[:trimmed_length]

        # Reshape and sum
        reshaped = trimmed_data.reshape(-1, rebin_factor)
        rebinned_data = np.sum(reshaped, axis=1)

        # Create new x-axis in terms of original bin numbers (bin centers)
        rebinned_x = np.arange(len(rebinned_data)) * rebin_factor + rebin_factor // 2

        print(
            f"Rebinning: {original_bins} -> {len(rebinned_data)} bins (factor: {rebin_factor})"
        )

        return rebinned_data, rebinned_x, rebin_factor

    def update_plots(self):
        """Update the plot display - FIXED to respect display_channels"""
        try:
            total_counts = 0
            channel_stats = {}

            print(f"Plot Update: All channels: {self.channels}")
            print(f"Plot Update: Display channels: {self.display_channels}")

            # Rebuild legend to only show displayed channels
            self._update_legend()

            # Process ALL channels but only show selected ones
            for channel in self.channels:
                if channel in self.mca_data and channel in self.curves:
                    raw_data = self.mca_data[channel]

                    if len(raw_data) == 0:
                        # No data - hide curve
                        self.curves[channel].setData([], [])
                        continue

                    # Check if this channel should be displayed
                    if channel not in self.display_channels:
                        # Channel has data but shouldn't be displayed - hide it
                        self.curves[channel].setData([], [])
                        print(
                            f"Plot Update: Hiding channel {channel} (not in display list)"
                        )
                        continue

                    # Channel should be displayed - process and show data
                    print(f"Plot Update: Processing channel {channel} for display")

                    # Rebin the data
                    rebinned_data, rebinned_x, rebin_factor = self.rebin_data(raw_data)

                    data_sum = np.sum(rebinned_data)
                    data_max = np.max(rebinned_data)

                    print(
                        f"Plot Update: Channel {channel} - rebinned bins={len(rebinned_data)}, sum={data_sum}, max={data_max}"
                    )

                    # Apply display range filter
                    mask = (rebinned_x >= self.energy_min) & (
                        rebinned_x <= self.energy_max
                    )
                    x_plot = rebinned_x[mask]
                    y_plot = rebinned_data[mask]

                    # Handle log scale - avoid log(0)
                    if self.log_scale:
                        y_plot = np.where(y_plot > 0, y_plot, 0.1)

                    if len(x_plot) > 0:
                        bin_width = rebin_factor if len(x_plot) > 1 else 1
                        x_edges = np.append(
                            x_plot - bin_width // 2, x_plot[-1] + bin_width // 2
                        )

                        self.curves[channel].setData(x_edges, y_plot)
                        print(f"Plot Update: Displayed channel {channel}")

                    total_ch_counts = np.sum(raw_data)
                    total_counts += total_ch_counts

                    channel_stats[channel] = {
                        "total": total_ch_counts,
                        "peak_bin": np.argmax(raw_data),
                        "peak_counts": np.max(raw_data),
                        "raw_bins": len(raw_data),
                        "display_bins": len(rebinned_data),
                        "rebin_factor": rebin_factor,
                    }

                else:
                    # Channel not in data or curves - hide it
                    if channel in self.curves:
                        self.curves[channel].setData([], [])

            # Update statistics display - only show displayed channels
            if self.display_channels and channel_stats:
                stats_text = f"Displayed: {total_counts:,} | "
                for ch in self.display_channels:
                    if ch in channel_stats:
                        stats = channel_stats[ch]
                        stats_text += f"Ch{ch}: {stats['total']:,} | "

                self.stats_label.setText(stats_text.rstrip(" | "))
            else:
                self.stats_label.setText("No channels selected for display")

            # One-shot auto-range (does not re-enable continuous auto-range,
            # so a manual zoom will stick until user re-checks Auto Scale)
            if self.auto_scale and total_counts > 0:
                y_min, y_max = self.plot_widget.getViewBox().childrenBounds()[1]
                if y_min is not None and y_max is not None:
                    padding = (y_max - y_min) * 0.05 or 1
                    self.plot_widget.setYRange(y_min - padding, y_max + padding)
                self.plot_widget.setXRange(self.energy_min, self.energy_max)

        except Exception as e:
            print(f"Error updating MCA plots: {e}")
            import traceback

            traceback.print_exc()

    def get_spectrum_data(self):
        """Get current spectrum data for saving (returns raw, not rebinned data)"""
        return self.mca_data.copy()

    def set_channels(self, channels):
        print(f"MCAPlotter: set_channels called with {channels}")

        for channel in self.channels:
            if channel in self.curves:
                self.plot_widget.removeItem(self.curves[channel])

        old_data = self.mca_data.copy()
        self.channels = channels
        self.display_channels = channels.copy()

        self.mca_data = {}
        for ch in self.channels:
            self.mca_data[ch] = old_data.get(ch, np.array([]))

        self.curves = {}
        for i, channel in enumerate(self.channels):
            color = self.colors[i % len(self.colors)]
            self.curves[channel] = self.plot_widget.plot(
                pen=pg.mkPen(color=color, width=2),
                name=f"Ch {channel}",
                stepMode=True,
            )

    def set_display_channels(self, channels):
        """Set which channels to display - FIXED VERSION"""
        print(f"MCAPlotter: set_display_channels called with {channels}")

        # Store the display channels
        self.display_channels = channels if channels else []

        print(f"MCAPlotter: display_channels set to {self.display_channels}")

        # Update the plots immediately to show/hide channels
        self.update_plots()

    def _update_legend(self):
        """Rebuild the legend to only show displayed channels"""
        try:
            # Remove existing legend
            if self.plot_widget.plotItem.legend is not None:
                self.plot_widget.plotItem.legend.scene().removeItem(
                    self.plot_widget.plotItem.legend
                )
                self.plot_widget.plotItem.legend = None

            # Create new legend and add only displayed channels
            self.plot_widget.addLegend()
            for channel in self.display_channels:
                if channel in self.curves:
                    curve = self.curves[channel]
                    # Add to legend manually
                    self.plot_widget.plotItem.legend.addItem(curve, f"Ch {channel}")
        except Exception as e:
            print(f"Error updating MCA legend: {e}")

    def get_channel_info(self):
        """Get current channel state for debugging"""
        return {
            "all_channels": self.channels,
            "display_channels": self.display_channels,
            "data_channels": list(self.mca_data.keys()),
            "curve_channels": list(self.curves.keys()),
            "data_counts": {
                ch: len(data) for ch, data in self.mca_data.items() if len(data) > 0
            },
        }
