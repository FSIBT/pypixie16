"""User interface to acquire data using pixie

Usage:
  pixie16-daq
  pixie16-daq --version

Options:
  --version  Show the version of pypixie16.

"""

import sys

from docopt import docopt

from pixie16.cli import version_text
from pixie16.ui import DataAcquisition, QApplication
import PyQt6.QtCore  # force the use of pyqt6 for matplotlib


def main():
    commands = docopt(__doc__, version=version_text())

    app = QApplication(sys.argv)
    window = DataAcquisition(app)
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
