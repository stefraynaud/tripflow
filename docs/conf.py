"""Sphinx configuration of the documentation."""

import os
import runpy
import sys
from pathlib import Path

HERE = Path(__file__).parent
sys.path[:0] = [str(HERE.parent), str(HERE / "_ext")]
# `tripflow --help` names the settings file: not that of the computer building this
os.environ["TRIPFLOW_SETTINGS"] = "<your configuration folder>/tripflow/settings.cfg"

from tripflow import __version__  # noqa: E402

project = "tripflow"
author = "Stephane Raynaud"
copyright = "2026, Stephane Raynaud"
release = version = __version__

extensions = [
    "myst_parser",
    "sphinx.ext.autodoc",
    "sphinx.ext.viewcode",
    "sphinxarg.ext",
    "tripflow_config",
]
exclude_patterns = ["_build"]
default_role = "code"  # the docstrings write `names` this way
myst_enable_extensions = ["colon_fence"]
myst_heading_anchors = 3
autodoc_member_order = "bysource"

# the application's icon, drawn as its build does: no image is kept for it
logo = HERE / "_build" / "logo.png"
logo.parent.mkdir(exist_ok=True)
runpy.run_path(str(HERE.parent / "packaging" / "logo.py"))["save"](logo, size=256)

html_theme = "sphinx_book_theme"
html_logo = html_favicon = str(logo)
html_title = f"tripflow {version}"
html_static_path = ["_static"]
html_css_files = ["custom.css"]
html_theme_options = {
    "logo": {"text": html_title},
    "repository_url": "https://github.com/stefraynaud/tripflow",
    "repository_branch": "main",
    "path_to_docs": "docs",
    "use_repository_button": True,
    "use_issues_button": True,
    "use_edit_page_button": True,
    "home_page_in_toc": True,
    "show_navbar_depth": 2,
}
