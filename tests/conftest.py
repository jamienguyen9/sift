"""Shared pytest fixtures: each loads a sample book and runs a full scan."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from samples import MARKUP_CH, RI, make_epub, make_web_epub
from sift.clean.spell import SpellBackend
from sift.common.config import Config
from sift.detect.scan import scan
from sift.device.reader import KOBO_ENV
from sift.epub.book import EpubBook

LEVELS = {"component", "system", "robustness", "security", "regression"}


def pytest_collection_modifyitems(config, items):
    """Each test's marker is its top folder (pytest -m system), so a test can't sit outside a level."""
    for item in items:
        level = item.path.relative_to(Path(__file__).parent).parts[0]
        if level not in LEVELS:
            raise pytest.UsageError(f"{item.nodeid}: tests go in one of these folders: {', '.join(sorted(LEVELS))}")
        item.add_marker(level)


@pytest.fixture(autouse=True)
def isolated_config(tmp_path, monkeypatch):
    """Point settings, ignore lists and saved scans at temp folders (never ~/.config or ~/.cache)."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))


@pytest.fixture(autouse=True)
def no_real_kobo(tmp_path, monkeypatch):
    """Look for a Kobo only in an empty folder: a plugged-in reader must never get test books.
    Kobo tests set SIFT_KOBO to their own fake device."""
    monkeypatch.setenv(KOBO_ENV, str(tmp_path / "not-a-kobo"))


@pytest.fixture(autouse=True)
def no_kepubify(request, monkeypatch):
    """Use the built-in KEPUB converter, so results don't depend on what this computer has installed.
    Tests marked needs_kepubify use the real tool, and are skipped where it is missing."""
    real = shutil.which
    if request.node.get_closest_marker("needs_kepubify"):
        if not real("kepubify"):
            pytest.skip("kepubify is not installed")
        return
    monkeypatch.setattr(shutil, "which", lambda name, *a, **kw: None if name == "kepubify" else real(name, *a, **kw))


@pytest.fixture()
def scanned(tmp_path):
    """The main sample book (names, quotes, whitespace traps), scanned."""
    book = EpubBook(make_epub(tmp_path / "book.epub"))
    cfg = Config(lang="en")
    cfg.spell = SpellBackend.create(cfg)
    assert cfg.spell is not None, "pyspellchecker should be installed for these tests"
    book.load(cfg.base_lang)
    issues = scan(book, cfg)
    assert not [w for w in cfg.warnings if "error" in w.lower()], cfg.warnings
    return book, cfg, issues


@pytest.fixture()
def web(tmp_path):
    """A scraped web-novel sample (watermarks, lookalike letters, en_US tags)."""
    book = EpubBook(make_web_epub(tmp_path / "web.epub"))
    cfg = Config(lang=book.language)
    cfg.spell = SpellBackend.create(cfg)
    book.load(cfg.base_lang)
    return book, cfg, scan(book, cfg)


@pytest.fixture()
def ri(tmp_path):
    """A novelfull-style sample (zero-width spam, footers, credits)."""
    book = EpubBook(make_epub(tmp_path / "ri.epub", ch1=RI))
    cfg = Config(lang="en")
    cfg.spell = SpellBackend.create(cfg)
    book.load("en")
    return book, cfg, scan(book, cfg)


@pytest.fixture()
def markup_book(tmp_path):
    """A sample with structural markup problems (not scanned)."""
    book = EpubBook(make_epub(tmp_path / "m.epub", ch1=MARKUP_CH))
    book.load("en")
    return book
