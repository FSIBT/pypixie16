# Contributing

Contributions are very welcome. The best way to contribute is to first get in contact
with us by filing an issue to see if your proposed changes can be easily added to the project.

Apart from contributing actual code, improvements of the documentations or
just bug-report or enhancement requests are also a good way to contribute.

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
supported Python versions, checks the code with ruff, and builds the
documentation for every push and pull request.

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
git tag -a v3.2.0 -m "Release 3.2.0"
git push origin v3.2.0
```

The tag runs the tests, waits for a maintainer to approve the deployment
in GitHub Actions, publishes the package on PyPI and creates a GitHub
release that uses the changelog section as release notes.
