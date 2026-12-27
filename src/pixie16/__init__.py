import functools
import inspect
import unittest.mock as mock

# Python 3.15+ imports these when they are first used (PEP 810), so code
# that only reads or converts data does not load Qt, the GUI modules and
# matplotlib (about 0.6 s). Older versions ignore __lazy_modules__.
# pipeline and control are not lazy: the pipeline registers its tasks
# and control is mocked below when they are imported.
__lazy_modules__ = ["pixie16.ui", "pixie16.scan", "pixie16.plot"]

from . import cli
from . import helper
from . import pipeline
from . import read
import pixie16.ui as ui
from . import analyze
from . import control
import pixie16.scan as scan
import pixie16.plot as plot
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
            names = _referenced_names(func.__code__)
            if "SDK" in names or names & found:
                found.add(name)
                changed = True
    return found


def _referenced_names(code) -> set[str]:
    """Global names used by `code`, including nested code objects.

    Before Python 3.12, comprehensions are separate code objects, so their
    names are not in the function's own ``co_names``.
    """
    names = set(code.co_names)
    for const in code.co_consts:
        if inspect.iscode(const):
            names |= _referenced_names(const)
    return names


def _without_pixie(func):
    """Run `func` with ``call_pixie=False``, for mock mode."""
    signature = inspect.signature(func)

    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        bound = signature.bind(*args, **kwargs)
        bound.arguments["call_pixie"] = False
        print(f"MOCK: {func.__module__}: {func.__name__} runs with call_pixie=False")
        return func(*bound.args, **bound.kwargs)

    return wrapper


def _make_mock(module_name: str, name: str) -> mock.Mock:
    def report(*args, **kwargs):
        print(f"MOCK: {module_name}: function {name} was called")

    return mock.Mock(name=f"{module_name}.{name}", side_effect=report)


if not SDK.load_library():
    if SDK.in_main_process():
        print("INFO Mocking pixie16.control since SDK library not found in ini file")
    for _name in sorted(_sdk_calling_functions(control)):
        setattr(control, _name, _make_mock(control.__name__, _name))
    # functions that can run without the pixie16 do so
    for _name, _obj in list(vars(control).items()):
        if (
            inspect.isfunction(_obj)
            and _obj.__module__ == control.__name__
            and "call_pixie" in inspect.signature(_obj).parameters
        ):
            setattr(control, _name, _without_pixie(_obj))
