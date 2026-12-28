"""Change logs: which book each belongs to, and what counts as cleaned."""

from __future__ import annotations

import json
from dataclasses import replace

from samples import make_toc_epub
from sift import session
from sift.epub.book import EpubBook
from sift.epub.metadata import read_metadata
from sift.files.library import file_stamp, list_books
from sift.files.rename import rename_book
from sift.files.settings import Defaults
from sift.session import ScanOptions

DIRTY = ["<h1>Chapter 1</h1><p>He waited... and waited.</p>"]
DIRTIER = DIRTY + ["<h1>Chapter 2</h1><p>Dawn came... at last... and stayed.</p>"]
WHO = {"title": "Story", "author": "Jo Bloggs"}


def book(folder, name="Story.epub", bodies=DIRTY, **meta):
    return make_toc_epub(folder / name, bodies, **(meta or WHO))


def clean(path):
    s = session.scan_book(path, ScanOptions(no_spelling=True))
    report = session.write_in_library(path, s, (s.ticked_ids(), "epub", False), Defaults())
    assert report.level == "information", report.text


def retitle(path, **changes):
    b = EpubBook(path)
    report = session.save_metadata_in_library(path, b, replace(read_metadata(b), **changes), file_stamp(path))
    assert report.level == "information", report.text


def status(folder):
    return {b.path.name: b.cleaned for b in list_books(folder)}


def applied(log):
    return len(json.loads(log.read_text("utf-8"))["applied"])


def test_only_a_clean_marks_a_book_as_cleaned(tmp_path):
    path = book(tmp_path)
    retitle(path, publisher="Someone")
    assert status(tmp_path) == {"Story.epub": False}
    clean(path)
    assert status(tmp_path) == {"Story.epub": True}
    retitle(path, publisher="Someone else")  # an edit afterwards doesn't hide it
    assert status(tmp_path) == {"Story.epub": True}


def test_a_log_records_what_it_was(tmp_path):
    path = book(tmp_path)
    clean(path)
    data = json.loads((tmp_path / "old" / "Story.epub.changes.json").read_text("utf-8"))
    assert (data["version"], data["kind"], data["output"]) == (1, "clean", "Story.epub")
    assert data["source"]["title"] == "Story" and data["source"]["authors"] == ["Jo Bloggs"]
    assert data["content"] and data["size"] == path.stat().st_size


def test_a_log_from_an_older_sift_still_counts(tmp_path):
    book(tmp_path)
    (tmp_path / "old").mkdir()
    book(tmp_path / "old")  # an original with no log says nothing
    assert status(tmp_path) == {"Story.epub": False}
    log = tmp_path / "old" / "Story.epub.changes.json"
    log.write_text("{damaged", "utf-8")
    assert status(tmp_path) == {"Story.epub": False}
    log.write_text('{"applied": []}', "utf-8")
    assert status(tmp_path) == {"Story.epub": True} and session.find_log(tmp_path / "Story.epub") == log
    log.write_text('{"metadata": ["title: A -> B"]}', "utf-8")
    assert status(tmp_path) == {"Story.epub": False}


def test_a_rename_keeps_the_latest_log_with_its_book(tmp_path):
    path = book(tmp_path)
    clean(path)
    first = applied(session.find_log(path))
    book(tmp_path, bodies=DIRTIER)  # a newer copy takes its place, and is cleaned too
    clean(path)
    second = applied(session.find_log(path))
    assert second > first
    new = rename_book(path, "{author} - {title}")
    assert new.name == "Jo Bloggs - Story.epub"
    assert applied(session.find_log(new)) == second and status(tmp_path) == {new.name: True}
    assert not list((tmp_path / "old").glob("Story*"))  # nothing left behind


def test_a_rename_leaves_another_books_numbered_name_alone(tmp_path):
    first = book(tmp_path)
    other = book(tmp_path, "Story (2).epub", title="Sequel", author="Jo Bloggs")
    clean(first)
    clean(other)
    rename_book(first, "{author} - {title}")
    assert (tmp_path / "old" / "Story (2).epub").is_file()
    assert (tmp_path / "old" / "Story (2).epub.changes.json").is_file()
    assert status(tmp_path) == {"Jo Bloggs - Story.epub": True, "Story (2).epub": True}


def test_a_book_renamed_outside_sift_keeps_its_history(tmp_path):
    path = book(tmp_path)
    clean(path)
    moved = path.rename(tmp_path / "My Story.epub")
    assert status(tmp_path) == {"My Story.epub": True}
    assert session.find_log(moved) == tmp_path / "old" / "Story.epub.changes.json"
    book(tmp_path, "Unrelated.epub", bodies=DIRTIER, title="Other", author="Al")  # red herring
    assert status(tmp_path)["Unrelated.epub"] is False and session.find_log(tmp_path / "Unrelated.epub") is None
