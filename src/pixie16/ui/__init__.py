# Python 3.15+ imports each GUI when it is first used (PEP 810), so a
# program that opens one of them does not load the others. Older
# versions ignore __lazy_modules__.
__lazy_modules__ = [
    "pixie16.ui.binary_browser",
    "pixie16.ui.coincidence",
    "pixie16.ui.DataAcquisition",
    "pixie16.ui.scope",
]

from PyQt6.QtWidgets import QApplication

from pixie16.ui.binary_browser import BinaryApp
from pixie16.ui.coincidence import CoincidenceApp
from pixie16.ui.DataAcquisition import DataAcquisition
from pixie16.ui.scope import PixieScopeApp

__all__ = [
    "QApplication",
    "BinaryApp",
    "CoincidenceApp",
    "DataAcquisition",
    "PixieScopeApp",
]
