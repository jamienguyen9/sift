"""Restore original: undo the last clean of a library book without deleting anything."""

from __future__ import annotations

from samples import make_toc_epub
from sift import session
from sift.files.library import file_stamp, list_books
from sift.files.settings import Defaults
from sift.session import ScanOptions

DIRTY = ["<h1>Chapter 1</h1><p>He waited... and waited.</p>"]


def book(folder, name="Story.epub"):
    return make_toc_epub(folder / name, DIRTY, title="Story", author="Jo Bloggs")


def clean(path, fmt="epub"):
    s = session.scan_book(path, ScanOptions(no_spelling=True))
    report = session.write_in_library(path, s, (s.ticked_ids(), fmt, False), Defaults())
    assert report.level != "error", report.text


def restore(path):
    return session.restore_original(path, file_stamp(path))


def everything(folder):
    return sorted(p.read_bytes() for p in folder.rglob("*.epub"))


def test_restore_brings_back_the_exact_original_and_keeps_the_cleaned_copy(tmp_path):
    path = book(tmp_path)
    original = path.read_bytes()
    clean(path)
    cleaned = path.read_bytes()
    report = restore(path)
    assert report.level == "information" and "Story.epub" in report.text, report.text
    assert path.read_bytes() == original
    assert cleaned in everything(tmp_path / "old") and original in everything(tmp_path / "old")
    assert not list_books(tmp_path)[0].cleaned and session.find_log(path) is None


def test_restore_steps_back_one_clean_at_a_time(tmp_path):
    path = book(tmp_path)
    original = path.read_bytes()
    clean(path)
    once = path.read_bytes()
    clean(path)
    assert restore(path).level == "information"
    assert path.read_bytes() == once and list_books(tmp_path)[0].cleaned
    assert restore(path).level == "information"
    assert path.read_bytes() == original and not list_books(tmp_path)[0].cleaned
    assert restore(path).level == "warning" and path.read_bytes() == original


def test_restoring_a_kepub_gives_back_the_epub(tmp_path):
    path = book(tmp_path)
    original = path.read_bytes()
    clean(path, "kepub")
    kepub = tmp_path / "Story.kepub.epub"
    assert restore(kepub).level == "information"
    assert path.read_bytes() == original and not kepub.exists()


def test_restore_refuses_when_it_would_guess(tmp_path):
    never = book(tmp_path, "Never.epub")
    assert restore(never).level == "warning"
    path = book(tmp_path)
    clean(path)
    cleaned = path.read_bytes()
    assert session.restore_original(path, (1, 1)).level == "error"  # changed since it was listed
    (tmp_path / "old" / "Story.epub").unlink()
    report = restore(path)
    assert report.level == "error" and "Story.epub" in report.text
    assert path.read_bytes() == cleaned
