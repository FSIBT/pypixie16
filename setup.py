"""Build the optional Rust extension ``pixie16._native``.

All package metadata is in pyproject.toml. This file only adds the
extension, which speeds up reading list-mode data. Without a Rust
toolchain, the build falls back to the pure-Python package, which gives
the same results (only slower).

Set ``PIXIE16_NO_EXTENSION=1`` to build the pure-Python package on
purpose, for example for the ``py3-none-any`` wheel.
"""

import os

from setuptools import setup
from setuptools_rust import Binding, RustExtension

rust_extensions = []
if os.environ.get("PIXIE16_NO_EXTENSION", "") in ("", "0"):
    rust_extensions.append(
        RustExtension(
            "pixie16._native",
            path="rust/Cargo.toml",
            binding=Binding.PyO3,
            optional=True,
            py_limited_api="auto",
            # editable installs (uv sync) would otherwise build a debug
            # extension, which is slower than the pure-Python backend
            debug=False,
        )
    )

setup(rust_extensions=rust_extensions)
