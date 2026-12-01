"""Shared pytest configuration.

Tests that need a real Pixie-16 crate are marked with
``@pytest.mark.hardware``. They are skipped unless pytest is run with
``--hardware``, so they never run in CI.
"""

import pytest


def pytest_addoption(parser):
    parser.addoption(
        "--hardware",
        action="store_true",
        default=False,
        help="run tests marked 'hardware' (needs a Pixie-16 crate)",
    )


def pytest_collection_modifyitems(config, items):
    if config.getoption("--hardware"):
        return
    skip_hardware = pytest.mark.skip(
        reason="needs Pixie-16 hardware (run pytest with --hardware)"
    )
    for item in items:
        if "hardware" in item.keywords:
            item.add_marker(skip_hardware)
