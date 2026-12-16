"""Sift: find and fix text problems in EPUB files, with a terminal UI."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("sift")  # pyproject.toml holds the only copy
except PackageNotFoundError:  # running from a checkout that isn't installed
    __version__ = "unknown"
