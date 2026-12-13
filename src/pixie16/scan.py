"""Functions that allow a 1d and 2d parameter scan using the pixie16.

During the parameter scan, one or two settings are changed and a MCA
histogram. The histogram is integrated and plotted against the
parameter.

Scan values (start, stop, step) of time parameters (unit us in
`PARAMETERS`) are given in ns and converted to us for the pixie16. All
other parameters are used as given, in the unit listed in `PARAMETERS`.

"""

# Python 3.15+ imports these when they are first used (PEP 810); older
# versions ignore __lazy_modules__.
__lazy_modules__ = ["matplotlib"]

from dataclasses import dataclass
import time
from typing import Optional

from matplotlib import pyplot as plt
import numpy as np
from rich.progress import Progress

from . import control

PARAMETERS = [
    ["TRIGGER_RISETIME", "us", "FASTLENGTH"],
    ["TRIGGER_FLATTOP", "us", "FASTGAP"],
    ["TRIGGER_THRESHOLD", "ADC units", "FASTTHRESH"],
    ["ENERGY_RISETIME", "us", "SLOWLENGTH"],
    ["ENERGY_FLATTOP", "us", "SLOWGAP"],
    ["TAU", "us", "PREAMPTAU"],
    ["TRACE_LENGTH", "us", "TRACELENGTH"],
    ["TRACE_DELAY", "us", "TRIGGERDELAY"],
    ["VOFFSET", "V", "OFFSETDAC"],
    ["XDT", "us", "XWAIT"],
    ["BASELINE_PERCENT", "%", "BASELINEPERCENT"],
    ["EMIN", "None", "ENERGYLOW"],
    ["BINFACTOR", "None", "LOG2EBIN"],
    ["CHANNEL_CSRA", "bit pattern", "CHANCSRA"],
    ["CHANNEL_CSRB", "bit pattern", "CHANCSRB"],
    ["BLCUT", "None", "BLCUT"],
    ["FASTTRIGBACKLEN", "us", "FASTTRIGBACKLEN"],
    ["CFDDelay", "us", "CFDDELAY"],
    ["CFDScale", "None", "CFDSCALE"],
    ["QDCLen0", "us", "QDCLEN0"],
    ["QDCLen1", "us", "QDCLEN1"],
    ["QDCLen2", "us", "QDCLEN2"],
    ["QDCLen3", "us", "QDCLEN3"],
    ["QDCLen4", "us", "QDCLEN4"],
    ["QDCLen5", "us", "QDCLEN5"],
    ["QDCLen6", "us", "QDCLEN6"],
    ["QDCLen7", "us", "QDCLEN7"],
    ["ExtTrigStretch", "us", "EXTTRIGSTRETCH"],
    ["MultiplicityMaskL", "bit pattern", "MULTIPLICITYMASKL"],
    ["MultiplicityMaskH", "bit pattern", "MULTIPLICITYMASKH"],
    ["ExternDelayLen", "us", "EXTERNDELAYLEN"],
    ["FtrigoutDelay", "us", "FTRIGOUTDELAY"],
    ["ChanTrigStretch", "us", "?"],
    ["VetoStretch", "us", "?"],
]
PARAMETER_NAMES = [x[0] for x in PARAMETERS]
PARAMETER_UNITS = {x[0]: x[1] for x in PARAMETERS}


def is_time_parameter(name: str) -> bool:
    """Return True if the pixie16 uses us for this parameter."""
    return PARAMETER_UNITS.get(name) == "us"


def scan_unit(name: str) -> str | None:
    """Return the unit used for scan values of a parameter (None if unitless)."""
    if is_time_parameter(name):
        return "ns"
    unit = PARAMETER_UNITS.get(name)
    if unit == "None":
        return None
    return unit


def to_pixie_value(name: str, value: float) -> float:
    """Convert a scan value to the value the pixie16 expects (ns -> us for times)."""
    if is_time_parameter(name):
        return value * 1e-3
    return value


def from_pixie_value(name: str, value: float) -> float:
    """Convert a value read from the pixie16 to scan units (us -> ns for times)."""
    if is_time_parameter(name):
        return value * 1e3
    return value


def check_parameter_name(name: str) -> None:
    """Raise a ValueError if `name` cannot be scanned."""
    if name not in PARAMETER_NAMES:
        raise ValueError(
            f"parameter {name} not known. Needs to be one of {','.join(PARAMETER_NAMES)}"
        )


@dataclass
class ScanParameter:
    """A convenient class to store scan parameters."""

    name: str
    module: int
    channel: int
    start: float
    stop: float
    step: float

    def range(self) -> np.ndarray:
        """Return the values that should be scanned."""
        if self.step <= 0:
            raise ValueError(f"step needs to be positive, got {self.step}")
        if self.stop < self.start:
            raise ValueError(f"stop ({self.stop}) is smaller than start ({self.start})")
        num = int(round((self.stop - self.start) / self.step)) + 1
        return np.linspace(self.start, self.stop, num)

    def label(self) -> str:
        """Axis label including the unit of the scan values."""
        label = f"M{self.module}-ch{self.channel} {self.name}"
        unit = scan_unit(self.name)
        if unit:
            label += f" [{unit}]"
        return label

    def set(self, value: float) -> float:
        """Set the parameter on the pixie16 (value in scan units).

        Returns the value read back from the pixie16 in scan units.
        """
        readback = control.set_channel_parameter(
            self.name, to_pixie_value(self.name, value), self.module, self.channel
        )
        try:
            return from_pixie_value(self.name, float(readback))
        except TypeError:  # e.g. mocked pixie16
            return value


def parameter_scan_1d(
    parameter: ScanParameter,
    dwelltime: int = 0,
    title: str | None = None,
    savefile: str | None = None,
):
    """Do a 1D parameter scan on the pixie16.

    This function assumes that the pixie16 is already booted and ready to take MCA data.
    """
    check_parameter_name(parameter.name)

    if title is None:
        title = "1d-Scan"

    myrange = parameter.range()

    X = []
    Y = []
    fig, ax = plt.subplots()

    with Progress() as progress:
        task = progress.add_task("Scan", total=len(myrange))
        for x in myrange:
            progress.update(task, description=f"Value: {x:.1f} ->")
            value = parameter.set(x)
            X.append(value)

            time.sleep(dwelltime)

            control.start_histogram_run()

            check = 1
            while check == 1:
                # Check Run Status
                plt.pause(1)
                check = control.check_run_status()
            out = control.read_histograms([(parameter.module, parameter.channel)])
            Y.append(np.sum(out))

            ax.clear()
            ax.set_title(title)
            ax.plot(X, Y, ".-")
            ax.set_xlabel(parameter.label())
            ax.set_ylabel("counts")
            fig.canvas.draw()
            plt.pause(0.001)
            progress.advance(task)

    if savefile:
        plt.savefig(savefile)
        print(f"saved plot in {savefile}")

    plt.show(block=True)
    return X, Y


def parameter_scan_2d(
    parameterA: ScanParameter,
    parameterB: ScanParameter,
    dwelltime: int = 0,
    title: str | None = None,
    savefile: str | None = None,
):
    """Do a 2D parameter scan on the pixie16.

    This function assumes that the pixie16 is already booted and ready to take MCA data.

    The data plotted will be from moduleB/channelB.
    """
    for parameter in [parameterA, parameterB]:
        check_parameter_name(parameter.name)

    if title is None:
        title = "2d-Scan"

    myrangeA = parameterA.range()
    myrangeB = parameterB.range()

    X = []
    Y = []
    Z = np.zeros((len(myrangeA), len(myrangeB)))

    fig, ax = plt.subplots()

    with Progress() as progress:
        task = progress.add_task("Scan", total=len(myrangeA) * len(myrangeB))
        for i, x in enumerate(myrangeA):
            Xvalue = parameterA.set(x)
            for j, y in enumerate(myrangeB):
                progress.update(task, description=f"X={x:.1f} Y={y:.1f} ->")
                Yvalue = parameterB.set(y)
                X.append(Xvalue)
                Y.append(Yvalue)

                time.sleep(dwelltime)

                control.start_histogram_run()

                check = 1
                while check == 1:
                    # Check Run Status
                    plt.pause(1)
                    check = control.check_run_status()
                out = control.read_histograms([(parameterB.module, parameterB.channel)])
                Z[i, j] = np.sum(out)

                ax.clear()
                ax.set_title(title)
                ax.imshow(
                    Z.T,
                    origin="lower",
                    extent=[myrangeA[0], myrangeA[-1], myrangeB[0], myrangeB[-1]],
                )
                ax.set_xlabel(parameterA.label())
                ax.set_ylabel(parameterB.label())
                fig.canvas.draw()
                plt.pause(0.001)
                progress.advance(task)

    if savefile:
        plt.savefig(savefile)
        print(f"saved plot in {savefile}")

    plt.show(block=True)
    return X, Y, Z
