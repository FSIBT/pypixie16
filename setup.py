"""Build the optional Rust extension ``pixie16._native``.

All package metadata is in pyproject.toml. This file only adds the
extension, which speeds up reading list-mode data. Without a Rust
toolchain, the build falls back to the pure-Python package, which gives
the same results (only slower).

Set ``PIXIE16_NO_EXTENSION=1`` to build the pure-Python package on
purpose, for example for the ``py3-none-any`` wheel. Set
``PIXIE16_REQUIRE_EXTENSION=1`` to fail if the extension does not build
(used for the platform wheels and in CI).
"""

import os

from setuptools import setup
from setuptools_rust import Binding, RustExtension


def _flag(name):
    return os.environ.get(name, "") not in ("", "0")


rust_extensions = []
if not _flag("PIXIE16_NO_EXTENSION"):
    rust_extensions.append(
        RustExtension(
            "pixie16._native",
            path="rust/Cargo.toml",
            binding=Binding.PyO3,
            optional=not _flag("PIXIE16_REQUIRE_EXTENSION"),
            py_limited_api="auto",
            # editable installs (uv sync) would otherwise build a debug
            # extension, which is slower than the pure-Python backend
            debug=False,
        )
    )

setup(rust_extensions=rust_extensions)
