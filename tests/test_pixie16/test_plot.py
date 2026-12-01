import matplotlib

matplotlib.use("Agg")

from matplotlib import pyplot as plt  # noqa: E402
from matplotlib.backends.backend_pdf import PdfPages  # noqa: E402
import numpy as np  # noqa: E402

import pixie16  # noqa: E402


class TestMCA:
    def test_given_ax_and_pdf(self, tmp_path):
        data = np.arange(64)
        fig, ax = plt.subplots()
        with PdfPages(tmp_path / "mca.pdf") as pdf:
            pixie16.plot.MCA(data, ax=ax, rebin=4, title="test", pdf=pdf)
            assert pdf.get_pagecount() == 1
        assert len(ax.lines) == 1
        assert len(ax.lines[0].get_ydata()) == 16
        plt.close(fig)

    def test_no_ax_and_pdf(self, tmp_path):
        with PdfPages(tmp_path / "mca.pdf") as pdf:
            pixie16.plot.MCA(np.arange(64), pdf=pdf)
            assert pdf.get_pagecount() == 1
