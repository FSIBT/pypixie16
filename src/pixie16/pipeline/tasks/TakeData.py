# Python 3.15+ imports these when they are first used (PEP 810); older
# versions ignore __lazy_modules__.
__lazy_modules__ = ["pixie16.control"]

import time

import numpy as np

from .. import task
import pixie16.control as control


PAUSE: float = 0.01  # wait between FIFO reads when there is not enough data
THRESHOLD: int = 64 * 1024  # minimum number of words to read from a FIFO
BOOT_PATTERN: int = 0x7F
DEFAULT_RUNTIME: int = 10
DEFAULT_MODULES: list[int] = [2]


class TakeData(task.Task):
    """
    Takes list-mode data from the pixie16 and sends it to the next task.

    Every item it sends is a list with one array of 32-bit words per
    module, as returned by ``control.read_list_mode_fifo``; a task such
    as GatherData or ConvertToEvents can process it further.

    The modules are booted when the task is started for the first time
    (or after the modules changed). Each start begins a list-mode run
    that ends after ``runtime`` seconds; the remaining data is then read
    and FINISHED is sent. Stopping the pipeline ends the run early.

    Configuration: ``modules`` (list of slots) and ``runtime`` (s).
    """

    def do_init(self) -> None:
        """
        Initializes the task.

        Notes:
            This method extends ``Task.do_init``.
        """

        self.config = {
            "modules": DEFAULT_MODULES,
            "runtime": DEFAULT_RUNTIME,
        }
        self.modules = DEFAULT_MODULES
        self.runtime = DEFAULT_RUNTIME
        self.booted_modules = None
        self.running = False
        self.start_time = 0.0

    def do_configure(self, config: dict):
        """
        Configures the task.

        Notes:
            This method extends ``Task.do_configure``.
        """

        self.modules = config.get("modules", self.config["modules"])
        self.runtime = config.get("runtime", self.config["runtime"])

    def boot(self) -> None:
        """Boot the modules and prepare them for taking data."""
        if not control.init_and_boot(
            modules=self.modules, verbose=False, boot_pattern=BOOT_PATTERN
        ):
            raise RuntimeError(f"Booting the pixie16 modules {self.modules} failed")
        control.adjust_offsets()
        control.unset_sync_mode()
        for module, _ in enumerate(self.modules):
            control.set_defaults_for_module(module)
        self.booted_modules = list(self.modules)

    def do_start(self) -> None:
        """
        Boots the modules if needed and starts a list-mode run.

        Notes:
            This method extends ``Task.do_start``.
        """

        if self.booted_modules != list(self.modules):
            self.boot()
        control.empty_all_fifos()
        control.start_list_mode_run()
        self.start_time = time.time()
        self.running = True

    def end_run(self) -> None:
        """End the run and send the data that is still in the FIFOs."""
        if not self.running:
            return
        self.running = False
        control.end_run()
        self.send_data(control.read_list_mode_fifo(check=False, modules=self.modules))

    def do_work(self, value: None) -> list[np.ndarray] | None:
        """
        Reads the FIFOs and ends the run after ``runtime`` seconds.

        Notes:
            This method extends ``Task.do_work``.
        """

        if not self.running:
            time.sleep(PAUSE)
            return None

        if time.time() - self.start_time >= self.runtime:
            self.end_run()
            self.send_finished()
            return None

        data = control.read_list_mode_fifo(threshold=THRESHOLD, modules=self.modules)
        if not data:
            time.sleep(PAUSE)
        return data

    def do_stop(self) -> None:
        """
        Ends the run early.

        Notes:
            This method extends ``Task.do_stop``.
        """

        self.end_run()
