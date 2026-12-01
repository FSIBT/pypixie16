import numpy as np
from fast_histogram import histogram2d


class PersistenceHistogram:
    def __init__(self, x_bins=1000, y_bins=400):
        self.x_bins = x_bins
        self.y_bins = y_bins
        self.histogram = np.zeros((y_bins, x_bins), dtype=np.uint32)
        self.x_range = None
        self.y_range = None
        self.trace_count = 0

    def reset(self):
        self.histogram.fill(0)
        self.x_range = None
        self.y_range = None
        self.trace_count = 0

    @staticmethod
    def _padded_range(data, margin):
        """Range covering ``data`` with a relative margin on both sides.

        The margin is taken from the magnitude of each limit, so it widens
        the range for negative values too (multiplying by 0.85/1.15 would
        shrink it). The upper limit is nudged up so that the maximum lands
        inside the last bin (histogram ranges exclude their upper edge).
        """
        lo = float(np.min(data))
        hi = float(np.max(data))
        lo -= margin * abs(lo)
        hi += margin * abs(hi)
        if hi <= lo:
            lo -= 0.5
            hi += 0.5
        return [lo, float(np.nextafter(hi, np.inf))]

    def _rebin(self, new_x_range, new_y_range):
        """Move the accumulated counts into bins for the new ranges."""
        if self.trace_count and self.histogram.any():
            old_x = np.linspace(*self.x_range, self.x_bins + 1)
            old_y = np.linspace(*self.y_range, self.y_bins + 1)
            x_centers = 0.5 * (old_x[:-1] + old_x[1:])
            y_centers = 0.5 * (old_y[:-1] + old_y[1:])
            yy, xx = np.meshgrid(y_centers, x_centers, indexing="ij")
            mask = self.histogram > 0
            rebinned, _, _ = np.histogram2d(
                yy[mask],
                xx[mask],
                bins=(self.y_bins, self.x_bins),
                range=(new_y_range, new_x_range),
                weights=self.histogram[mask],
            )
            self.histogram = np.rint(rebinned).astype(np.uint32)
        self.x_range = new_x_range
        self.y_range = new_y_range

    def add_trace(self, time_axis, trace_data):
        if len(time_axis) != len(trace_data):
            return

        x_range = self._padded_range(time_axis, 0.0)
        y_range = self._padded_range(trace_data, 0.15)

        if self.x_range is None:
            self.x_range = x_range
            self.y_range = y_range
        else:  # expand ranges if needed, keeping the counts collected so far
            new_x_range = [
                min(self.x_range[0], x_range[0]),
                max(self.x_range[1], x_range[1]),
            ]
            new_y_range = [
                min(self.y_range[0], y_range[0]),
                max(self.y_range[1], y_range[1]),
            ]
            if new_x_range != self.x_range or new_y_range != self.y_range:
                self._rebin(new_x_range, new_y_range)

        # Add trace to histogram
        hist_2d = histogram2d(
            time_axis,
            trace_data,
            bins=(self.x_bins, self.y_bins),
            range=(self.x_range, self.y_range),
        ).T

        self.histogram += hist_2d.astype(np.uint32)
        self.trace_count += 1

    def get_image_data(self, log_scale=True):
        if self.trace_count == 0 or self.x_range is None:
            return None, None, None

        if log_scale:
            # Add 1 to avoid log(0)
            img_data = np.log10(self.histogram + 1)
        else:
            img_data = self.histogram.copy()

        return img_data, self.x_range, self.y_range
