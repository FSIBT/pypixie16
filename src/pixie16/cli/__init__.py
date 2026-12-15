"""Command line tools of pypixie16."""


def version_text() -> str:
    """Return the version of pypixie16 and which backend decodes the data.

    Used for ``--version`` of the command line tools. The backend is the
    Rust extension or, if it is not available or PIXIE16_PURE_PYTHON is
    set, the Python fallback.
    """
    from .._version import __version__
    from ..read.list_mode.columnar import BACKEND

    backend = "Rust extension" if BACKEND == "rust" else "Python fallback"
    return f"pypixie16 {__version__} ({backend})"
