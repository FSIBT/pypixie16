import inspect
import unittest.mock as mock

from . import cli
from . import helper
from . import pipeline
from . import read
from . import ui
from . import analyze
from . import control
from . import scan
from . import plot
from . import C_library_sdk as SDK
from ._version import __version__, __version_tuple__

tasks = pipeline.tasks

__all__ = [
    "cli",
    "helper",
    "pipeline",
    "read",
    "ui",
    "analyze",
    "control",
    "scan",
    "plot",
    "tasks",
    "__version__",
    "__version_tuple__",
]


def _sdk_calling_functions(module) -> set[str]:
    """Return the names of the functions in `module` that talk to the SDK.

    A function counts if it is defined in `module` (not imported) and
    references `SDK` directly or calls another such function. Helpers
    that take a `call_pixie` argument can run without hardware and are
    excluded, as are context managers (they only wrap other functions
    that get mocked themselves).
    """
    functions = {
        name: obj
        for name, obj in vars(module).items()
        if inspect.isfunction(obj)
        and obj.__module__ == module.__name__
        and "call_pixie" not in inspect.signature(obj).parameters
        and inspect.unwrap(obj) is obj
    }
    found: set[str] = set()
    changed = True
    while changed:
        changed = False
        for name, func in functions.items():
            if name in found:
                continue
            names = set(func.__code__.co_names)
            if "SDK" in names or names & found:
                found.add(name)
                changed = True
    return found


def _make_mock(module_name: str, name: str) -> mock.Mock:
    def report(*args, **kwargs):
        print(f"MOCK: {module_name}: function {name} was called")

    return mock.Mock(name=f"{module_name}.{name}", side_effect=report)


if not SDK.load_library():
    print("INFO Mocking pixie16.control since SDK library not found in ini file")
    for _name in sorted(_sdk_calling_functions(control)):
        setattr(control, _name, _make_mock(control.__name__, _name))
