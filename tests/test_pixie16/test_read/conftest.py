"""Shared fixtures and helpers for list-mode data reader tests."""

from pathlib import Path

import pytest

from listmode_helpers import make_event_words


# ---------------------------------------------------------------------------
# make_event_words — builds a valid Pixie16 binary event as a uint32 array
# ---------------------------------------------------------------------------


@pytest.fixture(name="make_event_words")
def make_event_words_fixture():
    """Pytest fixture returning the make_event_words helper function."""
    return make_event_words


# ---------------------------------------------------------------------------
# Benchmark baseline hint
# ---------------------------------------------------------------------------


def pytest_terminal_summary(terminalreporter, exitstatus, config):
    baseline_dir = Path(__file__).parent / ".benchmarks"
    has_baseline = baseline_dir.exists() and any(baseline_dir.rglob("*.json"))
    if not has_baseline:
        terminalreporter.write_sep("-", "benchmark baseline hint")
        terminalreporter.write_line(
            "No baseline saved yet. After reviewing results, run:"
        )
        terminalreporter.write_line(
            "  pytest tests/test_pixie16/test_read/test_benchmark.py"
            " --benchmark-save=baseline"
            " --benchmark-storage=tests/test_pixie16/test_read/.benchmarks/"
        )
        terminalreporter.write_line("To compare against a saved baseline:")
        terminalreporter.write_line(
            "  pytest tests/test_pixie16/test_read/test_benchmark.py"
            " --benchmark-compare=baseline"
            " --benchmark-storage=tests/test_pixie16/test_read/.benchmarks/"
        )


@pytest.fixture(params=["python", "rust"])
def backend(request, monkeypatch):
    """Run a test with each decoder backend (rust only if it is built)."""
    from pixie16.read.list_mode import _python_backend, columnar

    if request.param == "rust":
        native = pytest.importorskip("pixie16._native")
        monkeypatch.setattr(columnar, "_decode_words", native.decode_words)
    else:
        monkeypatch.setattr(columnar, "_decode_words", _python_backend.decode_words)
    return request.param
