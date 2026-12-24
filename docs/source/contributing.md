# Contributing

Contributions are very welcome. The best way to contribute is to first get in contact
with us by filing an issue to see if your proposed changes can be easily added to the project.

Apart from contributing actual code, improvements of the documentations or
just bug-report or enhancement requests are also a good way to contribute.

## Building from source

Reading list-mode data uses a compiled extension written in Rust
(`rust/`, built by setuptools-rust). To build it, install a Rust
toolchain, for example with [rustup](https://rustup.rs):

```
curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh
```

(on Windows, run `rustup-init.exe` and install the Visual Studio C++
build tools). `pip install -e .` and `uv sync` then build the extension
in place, as `src/pixie16/_native.*`; uv rebuilds it when a file in
`rust/` changes, pip needs to be run again. Without a Rust toolchain,
the package installs without the extension and uses the slower numpy
backend, which gives the same results. Set `PIXIE16_REQUIRE_EXTENSION=1`
to make the build fail instead, or `PIXIE16_NO_EXTENSION=1` to skip the
extension. `pixie16.read.BACKEND` says which backend is used.

The tests in `tests/test_pixie16/test_read/` run the decoder with both
backends. To run the whole suite with the numpy backend, set
`PIXIE16_PURE_PYTHON=1`. After changing the Rust code, run
`cargo fmt` and `cargo clippy` in `rust/`.

## Coding guidelines

We use [ruff](https://docs.astral.sh/ruff/) to lint and format the code,
and pre-commit to run it on every commit.

Please run the tests before submitting any code:
```
pip install -e ".[test]"
python -m pytest
```
or, with [uv](https://docs.astral.sh/uv/), `uv sync --extra test` and
`uv run pytest`. The GUI tests run without a display if you set
`QT_QPA_PLATFORM=offscreen`.

Tests that need a Pixie-16 crate are marked with
`@pytest.mark.hardware` and are skipped unless you run
`python -m pytest --hardware`; they never run in CI.

GitHub Actions runs the tests on Linux, Windows and macOS for all
supported Python versions, once with each decoder backend, checks the
code with ruff, and builds the documentation for every push and pull
request.

To get a copy of the repository, you can clone it using

```
git clone git@github.com:FSIBT/pypixie16.git
```

To enable the git-pre-commit hooks, please run

```
pip install pre-commit
pre-commit install
```

from within the git repository.

And use the [issue tracker](https://github.com/FSIBT/pypixie16/issues) and pull requests on GitHub.

## Making a release

Move the entries in `CHANGELOG.md` from *Unreleased* to a new section
for the version, commit this to `main`, and then create and push a tag
that starts with `v`:

```
git tag -a v4.0.0 -m "Release 4.0.0"
git push origin v4.0.0
```

Push the commit to `main` before the tag: the release waits for the
tests that the push to `main` runs (if they fail or are cancelled,
re-run them, then re-run the release), then builds the wheels (one
abi3 wheel with the Rust extension per platform, plus a pure-Python
wheel and the sdist), waits
for a maintainer to approve the deployment in GitHub Actions, publishes
the package on PyPI and creates a GitHub release that uses the
changelog section as release notes.
