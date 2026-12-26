#!/usr/bin/env python3
"""Take the pictures of the programs for the documentation, without hardware.

  python docs/make_pictures.py                 all pictures
  python docs/make_pictures.py scope daq       only these programs

Each program runs offscreen in its own process, with a temporary home
directory, so that it neither finds nor changes the data and settings of
the user. The data is simulated (see `simulate`) or comes from the files
in the repository.
"""

import argparse
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
PICTURES = ROOT / "docs/source/images"
EXAMPLES = ROOT / "docs/source/examples"
FILES = ROOT / "tests/files"

# ---- Simulated data: a Na-22 source between two NaI detectors

BASELINE = 1000  # ADC units
ADC_PER_KEV = 5
ENERGY_PER_KEV = 10
GAIN = (1, 0.92)  # of the two channels
TRACE_SAMPLES = 1000  # of 2 ns
TRACE_DELAY = 0.8  # µs
RISE, DECAY = 25, 230  # ns


def deposited_energy(rng, gamma, n):
    """Energies (keV) that `n` gammas leave in a detector."""
    alpha = gamma / 511
    # Compton scattering, sampled from the Klein-Nishina cross section
    cos = rng.uniform(-1, 1, 20 * n)
    ratio = 1 / (1 + alpha * (1 - cos))
    weight = ratio**2 * (ratio + 1 / ratio - 1 + cos**2)
    ratio = ratio[rng.uniform(0, 2, len(ratio)) < weight][:n]
    energy = gamma * (1 - ratio)
    full = rng.random(n) < (0.55 if gamma < 600 else 0.35)
    energy[full] = gamma
    sigma = 0.07 / 2.355 * np.sqrt(662 * np.maximum(energy, 1))
    return rng.normal(energy, sigma)


def simulate(filename, n):
    """Write a list-mode file with `n` decays, seen by channels 0 and 1."""
    rng = np.random.default_rng(22)
    decay_times = np.cumsum(rng.exponential(1e6, n)) + 1e6  # ns
    hits = []
    pair = deposited_energy(rng, 511, 2 * n).reshape(n, 2)
    third = deposited_energy(rng, 1275, n)
    kind = rng.random(n)
    for i, t in enumerate(decay_times):
        if kind[i] < 0.5:  # both photons of the annihilation
            energies = pair[i]
        elif kind[i] < 0.8:  # only one of them
            energies = [pair[i, 0], 0] if kind[i] < 0.65 else [0, pair[i, 1]]
        else:
            energies = [third[i], 0] if kind[i] < 0.9 else [0, third[i]]
        for channel, energy in enumerate(energies):
            if energy > 25:
                hits.append((t + channel * 5 + rng.normal(0, 8), channel, energy))
    hits.sort()

    samples = 2 * np.arange(TRACE_SAMPLES) - 1000 * TRACE_DELAY
    header, length = 4, 4 + TRACE_SAMPLES // 2
    events = np.zeros((len(hits), length), dtype="<u4")
    for event, (t, channel, energy) in zip(events, hits):
        energy *= GAIN[channel]
        clock = int(t // 10)
        dt = np.maximum(samples - t % 10, 0)
        pulse = (1 - np.exp(-dt / RISE)) * np.exp(-dt / DECAY) * 1.45
        trace = BASELINE + ADC_PER_KEV * energy * pulse
        trace += rng.normal(0, 4, TRACE_SAMPLES)
        event[0] = length << 17 | header << 12 | 2 << 4 | channel
        event[1] = clock & 0xFFFFFFFF
        event[2] = 1 << 29 | clock >> 32
        event[3] = 1 << 31 | TRACE_SAMPLES << 16 | int(energy * ENERGY_PER_KEV)
        event[header:] = np.clip(trace, 0, 2**14 - 1).astype("<u2").view("<u4")
    events.tofile(filename)


# ---- The programs


def wait(app, condition, timeout=120):
    """Run the program until `condition()` is true or, for a number, so long."""
    start = time.time()
    while time.time() - start < timeout:
        app.processEvents()
        if condition() if callable(condition) else time.time() - start > condition:
            return
        time.sleep(0.01)
    raise TimeoutError("the program did not get ready for its picture")


def save(widget, name):
    """Save a picture of a widget."""
    path = PICTURES / f"{name}.png"
    picture = widget.grab()
    picture.save(str(path), quality=0)  # the smallest file, still without loss
    size = path.stat().st_size // 1000
    print(f"PICTURE {path.name} {picture.width()}x{picture.height()} {size} kB")


def scope(app):
    from PyQt6.QtWidgets import QSplitter

    from pixie16.ui import PixieScopeApp

    simulate("simulated-na22.bin", 20_000)
    simulate("short.bin", 2_000)

    window = PixieScopeApp(dummy_mode=True, channels=[0, 1])
    window.resize(1300, 820)
    # the settings that fit to the simulated detectors, as if read from a module
    plotter = window.spectrum_tab
    for channel in (0, 1):
        for name, value in {
            "TRIGGER_THRESHOLD": 40,
            "TRIGGER_RISETIME": 0.1,
            "TRIGGER_FLATTOP": 0.05,
            "ENERGY_RISETIME": 0.2,
            "ENERGY_FLATTOP": 0.06,
            "TAU": DECAY / 1000,
            "TRACE_LENGTH": 2 * TRACE_SAMPLES / 1000,
            "TRACE_DELAY": TRACE_DELAY,
            "FastTrigBackLen": 0.2,
            "ChanTrigStretch": 0.05,
            "ExternDelayLen": 0.3,
        }.items():
            window.pixie_hw.update_parameter(name, value, 0, channel)
            plotter.set_hardware_parameter(name, value)
        plotter.trace_delay_ns[channel] = 1000 * TRACE_DELAY
    window.show()
    loader = window.binary_loader
    loader.rate_spin.setValue(8000)

    def replay(filename, until=lambda: not window.is_acquiring):
        loader._start_background_loading(filename)
        wait(app, lambda: str(loader.current_file) == filename)
        window.start_acquisition()
        wait(app, 1)
        wait(app, until)

    def tab(name):
        tabs = plotter.tab_widget
        tabs.setCurrentIndex([tabs.tabText(i) for i in range(tabs.count())].index(name))

    histogram = plotter.histogram_tab
    histogram.energy_max_spin.setValue(15000)
    histogram.bins_spin.setValue(300)
    histogram.auto_scale_cb.setChecked(True)
    replay("simulated-na22.bin")
    wait(app, 0.5)
    save(window, "scope-histogram")
    histogram.toggle_fwhm_window()
    histogram.fwhm_widget.roi_selector.add_roi(4750, 5500)
    histogram.fwhm_widget.update_roi_status()
    histogram.fwhm_widget.run_analysis()
    histogram.fwhm_window.resize(680, 400)
    wait(app, 0.5)
    save(window, "scope-fwhm")
    save(histogram.fwhm_window, "scope-fwhm-window")
    histogram.toggle_fwhm_window()

    tab("Raw Traces")
    wait(app, 0.5)
    save(window, "scope-raw-traces")

    tab("Single Channel Analysis")
    plotter.fast_trigger_cb.setChecked(True)
    plotter.energy_filter_cb.setChecked(True)
    plotter.cfd_cb.setChecked(True)
    plotter.update_plots()
    wait(app, 0.5)
    save(window, "scope-single-channel-analysis")

    plotter.fast_trigger_cb.setChecked(False)
    plotter.energy_filter_cb.setChecked(False)
    plotter.cfd_cb.setChecked(False)
    plotter.single_persistence_cb.setChecked(True)
    replay("short.bin")
    wait(app, 0.5)
    save(window, "scope-persistence")

    def coincidence_shown():
        """The last event of channel A was in a coincidence."""
        logic = plotter.coincidence_tab.binary_data.get_latest_data()["ch_a"]
        trigger = logic["validated_trig_for_processing"]
        return trigger is not None and trigger.any()

    tab("Coincidence Logic")
    loader.rate_spin.setValue(300)
    replay("short.bin", until=coincidence_shown)
    plotter.coincidence_tab.update_visualization()
    save(window, "scope-coincidence-logic")

    window.stop_acquisition()

    loader.rate_spin.setValue(8000)
    window.mode_combo.setCurrentText("MCA Mode")
    window.parameter_controls.param_header_btn.click()
    window.centralWidget().findChild(QSplitter).setSizes([860, 440])
    mca = window.spectrum_tab
    mca.target_bins_spin.setValue(8192)
    mca.log_scale_cb.setChecked(False)
    mca.energy_max_spin.setValue(7500)
    replay("simulated-na22.bin")
    wait(app, 1)
    save(window, "scope-mca")
    window.close()


def daq(app):
    sys.path.insert(0, str(EXAMPLES))
    from daq_with_spectrum import DaqWithSpectrum

    window = DaqWithSpectrum(app)
    window.resize(1050, 620)
    window.show()
    window.start_run()
    wait(app, 25)
    save(window, "daq")
    window.timer.stop()
    window.pipeline.quit(timeout=10)


def binary_browser(app):
    from PyQt6.QtWidgets import QTableView

    from pixie16.ui import BinaryApp

    name = "RUN-2026-12-11-00013"
    window = BinaryApp(app)
    window.resize(1100, 760)
    window.open_file(
        FILES / f"traces/{name}-binary-2026-12-11-20-02-37-with-cfd-mod0.bin"
    )
    window.load_settings_file(
        FILES / f"traces/{name}-settings-2026-12-11-20-02-37-with-cfd.json"
    )
    wait(app, 1)
    save(window, "binary-browser-data")
    window.tabs.setCurrentWidget(window.filterview)
    wait(app, 1)
    save(window, "binary-browser-filters")

    window.tabs.setCurrentWidget(window.datatab)
    window.dataview.setSelectionMode(QTableView.SelectionMode.MultiSelection)
    for row in range(1, 8):
        window.dataview.selectRow(row)
    window.tabs.setCurrentWidget(window.traces)
    wait(app, 1)
    save(window, "binary-browser-traces")

    simulate("simulated-na22.bin", 10_000)
    window.open_file(Path("simulated-na22.bin").resolve())
    window.tabs.setCurrentWidget(window.mca)
    wait(app, 1)
    save(window, "binary-browser-mca")
    window.close()


def coincidence(app):
    from pixie16.ui import CoincidenceApp

    window = CoincidenceApp(app)
    window.resize(1000, 700)
    # in FPGA cycles; channel 2 fires too late for a coincidence
    window.data.position = [20, 28, 75]
    for box in window.data.channel_widgets:
        box.vstack.value = {
            "Trigger Delay": 5,
            "Trigger Stretch": 20,
            "Validation Delay": 35,
            "Validation Stretch": 25,
        }
    window.data.update()
    wait(app, 1)
    save(window, "coincidence")
    window.close()


def read_events(app):
    import matplotlib

    matplotlib.use("agg")
    import matplotlib.pyplot as plt

    plt.rcParams.update(
        {"figure.figsize": (6, 4), "figure.constrained_layout.use": True}
    )
    exec((EXAMPLES / "read_events.py").read_text(), {})
    path = PICTURES / "read-events.png"
    plt.savefig(path, dpi=130)
    print(f"PICTURE {path.name} {path.stat().st_size // 1000} kB")


PROGRAMS = {
    "read-events": read_events,
    "scope": scope,
    "daq": daq,
    "binary-browser": binary_browser,
    "coincidence": coincidence,
}


def run_here(name):
    """Take the pictures of one program, in the current process."""
    from PyQt6.QtWidgets import QApplication

    app = QApplication([])
    app.setStyle("Fusion")
    PROGRAMS[name](app)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("programs", nargs="*", metavar="PROGRAM")
    parser.add_argument("--here", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if unknown := set(args.programs) - set(PROGRAMS):
        parser.error(f"unknown {', '.join(unknown)}; use {', '.join(PROGRAMS)}")
    if args.here:
        return run_here(args.programs[0])

    processes = []
    with tempfile.TemporaryDirectory() as folder:
        for name in args.programs or PROGRAMS:
            home = Path(folder) / name
            home.mkdir()
            env = {k: v for k, v in os.environ.items() if not k.startswith("XDG_")}
            env |= {"HOME": str(home), "QT_QPA_PLATFORM": "offscreen"}
            command = [sys.executable, str(Path(__file__).resolve()), "--here", name]
            processes.append(subprocess.Popen(command, cwd=home, env=env))
        codes = [process.wait() for process in processes]
    sys.exit(any(codes))


if __name__ == "__main__":
    main()
