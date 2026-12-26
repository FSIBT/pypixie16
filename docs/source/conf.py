# Configuration file for the Sphinx documentation builder.
#
# This file only contains a selection of the most common options. For a full
# list see the documentation:
# https://www.sphinx-doc.org/en/master/usage/configuration.html

# -- Path setup --------------------------------------------------------------

# If extensions (or modules to document with autodoc) are in another directory,
# add these directories to sys.path here. If the directory is relative to the
# documentation root, use os.path.abspath to make it absolute, like shown here.
#
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.abspath("../.."))
on_rtd = os.environ.get("READTHEDOCS") == "True"

# ctypes doesn't seem to work with autodoc_mock_imports...and we have
# to manually import it so that it doesn't try to import the dll
from unittest.mock import MagicMock


class Mock(MagicMock):
    @classmethod
    def __getattr__(cls, name):
        return MagicMock()


# Without XIA's library, pixie16 replaces the functions in pixie16.control
# that need it, and they would be missing here. So use a temporary config
# file with a library: ctypes is mocked below, so it is never loaded. This
# also makes the pages independent of the config file of the user.
config_home = tempfile.TemporaryDirectory()
config_file = Path(config_home.name) / "PIXIE16" / "config.ini"
config_file.parent.mkdir()
config_file.write_text("[Libraries]\nsdk = mocked\n")
os.environ["XDG_CONFIG_HOME"] = config_home.name

MOCK_MODULES = [
    "ctypes",
]
sys.modules.update((mod_name, Mock()) for mod_name in MOCK_MODULES)

# for all other libraries we can let autodoc know to mock them.
autodoc_mock_imports = [
    "fast_histogram",
    "pint",
    "matplotlib",
    "rich",
    "PyQt6",
    "pyqtgraph",
    "scipy",
    "lmfit",
    "numba",
]
# -- Project information -----------------------------------------------------

project = "pixie16"
copyright = "2019-2026, The Regents of the University of California through Lawrence Berkeley National Laboratory (subject to receipt of any required approvals from the U.S. Dept. of Energy). All rights reserved"
author = "Arun Persaud et al."

# The full version, including alpha/beta/rc tags
import importlib.metadata

try:
    release = importlib.metadata.version("pypixie16")
except importlib.metadata.PackageNotFoundError:
    release = "unknown"
version = ".".join(release.split(".")[:2])  # needed for the epub

# -- General configuration ---------------------------------------------------

# seems to be needed for RTD
master_doc = "index"

# Add any Sphinx extension module names here, as strings. They can be
# extensions coming with Sphinx (named 'sphinx.ext.*') or your custom
# ones.
extensions = [
    "sphinx.ext.autodoc",
    "sphinx.ext.napoleon",
    "myst_parser",
    "sphinx_copybutton",
    "sphinx_design",
]

# copy only the commands
copybutton_prompt_text = r">>> |\.\.\. |\$ "
copybutton_prompt_is_regexp = True

# definition lists are used in the pages for the command line tools
myst_enable_extensions = ["deflist"]

# Add any paths that contain templates here, relative to this directory.
templates_path = ["_templates"]

# List of patterns, relative to source directory, that match files and
# directories to ignore when looking for source files.
# This pattern also affects html_static_path and html_extra_path.
exclude_patterns = []


# -- Options for HTML output -------------------------------------------------

# The theme to use for HTML and HTML Help pages.  See the documentation for
# a list of builtin themes.
#
html_theme = "pydata_sphinx_theme"
html_title = "pypixie16"
html_css_files = ["pixie16.css"]
html_theme_options = {
    "logo": {"text": "pypixie16"},
    "icon_links": [
        {
            "name": "GitHub",
            "url": "https://github.com/FSIBT/pypixie16",
            "icon": "fa-brands fa-github",
        },
        {
            "name": "PyPI",
            "url": "https://pypi.org/project/pypixie16",
            "icon": "fa-brands fa-python",
        },
    ],
    "footer_start": ["copyright"],
    "footer_end": ["theme-version"],
}
# these pages have no other pages in their section to list at the side
html_sidebars = {
    page: []
    for page in ["index", "getting_started", "reading-list-mode-data", "contributing"]
}

# Add any paths that contain custom static files (such as style sheets) here,
# relative to this directory. They are copied after the builtin static files,
# so a file named "default.css" will overwrite the builtin "default.css".
html_static_path = ["_static"]
source_suffix = {
    ".rst": "restructuredtext",
    ".md": "markdown",
}
