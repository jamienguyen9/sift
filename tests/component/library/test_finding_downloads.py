"""Sorting the downloads folder for i in the library: updates, stories found in old/, new books, skipped files."""

from __future__ import annotations

import os
import shutil
from dataclasses import replace

import pytest

from samples import make_toc_epub
from sift import session
from sift.epub.book import EpubBook
from sift.epub.metadata import read_metadata
from sift.files.library import OLD_DIR, file_stamp, list_books
from sift.session import FROM_OLD, NEW, SKIP, UPDATE, BatchRequest, ScanOptions, downloads, find_downloads, run_batch

OLD = ["<h1>Chapter 1</h1><p>He waited... and waited.</p>"]
NEWER = OLD + ["<h1>Chapter 2</h1><p>Dawn came... at last.</p>"]
JANE = {"title": "Long Road", "author": "Jane Doe"}


def folders(tmp_path):
    lib, dl = tmp_path / "Books", tmp_path / "Downloads"
    lib.mkdir()
    dl.mkdir()
    return lib, dl


def cleaned(lib, name="Long Road.epub", **meta):
    """A library book cleaned once (its original and change log in old/)."""
    book = make_toc_epub(lib / name, OLD, **(meta or JANE))
    run_batch(BatchRequest([book], "epub", False, False, False), ScanOptions(no_spelling=True))
    return lib / name


def find(lib, dl):
    return find_downloads(dl, lib, list_books(lib))


def test_a_newer_download_of_a_library_book_is_an_update(tmp_path):
    lib, dl = folders(tmp_path)
    book = cleaned(lib)
    make_toc_epub(dl / "long-road-new.epub", NEWER, **JANE)
    [row] = find(lib, dl)
    assert (row.kind, row.target, row.ticked, row.stamp) == (UPDATE, book, True, file_stamp(book))
    assert row.log is not None and row.log.parent.name == OLD_DIR
    assert row.note == "replaces Long Road"


def test_a_library_book_never_cleaned_is_still_updated_with_default_fixes(tmp_path):
    lib, dl = folders(tmp_path)
    make_toc_epub(lib / "Long Road.epub", OLD, **JANE)
    make_toc_epub(dl / "new.epub", NEWER, **JANE)
    [row] = find(lib, dl)
    assert (row.kind, row.log, row.ticked) == (UPDATE, None, False)  # no same-story check, hand edits not kept
    assert row.note == "replaces Long Road (never cleaned with Sift: tick to replace it)"


def test_a_story_only_in_old_comes_in_cleaned_like_last_time(tmp_path):
    lib, dl = folders(tmp_path)
    whole = cleaned(lib)
    shutil.move(whole, lib / OLD_DIR / "Long Road (2).epub")  # split: the whole book went to old/
    make_toc_epub(lib / "Long Road 1 - Start.epub", OLD, title="Long Road 1: Start", author="Jane Doe",
                  series="Long Road", series_index="1")  # fmt: skip
    make_toc_epub(dl / "long-road.epub", NEWER, **JANE)
    [row] = find(lib, dl)
    assert (row.kind, row.target) == (FROM_OLD, lib / OLD_DIR / "Long Road.epub.changes.json")
    assert row.note == "new; cleaned like Long Road last time"


def test_red_herrings_are_new_books(tmp_path):
    lib, dl = folders(tmp_path)
    cleaned(lib)
    make_toc_epub(dl / "other author.epub", NEWER, title="Long Road", author="John Roe")
    make_toc_epub(dl / "no author.epub", NEWER, title="Long Road")
    make_toc_epub(dl / "volume.epub", OLD, title="Long Road 1: Start", author="Jane Doe",
                  series="Long Road", series_index="1")  # fmt: skip
    rows = find(lib, dl)
    assert [(r.path.name, r.kind, r.note) for r in rows] == [
        ("no author.epub", NEW, "new book"),
        ("other author.epub", NEW, "new book"),
        ("volume.epub", NEW, "new book"),
    ]


def test_broken_and_half_written_files_are_skipped(tmp_path):
    lib, dl = folders(tmp_path)
    (dl / "empty.epub").write_bytes(b"")
    (dl / "junk.epub").write_bytes(b"not a zip at all")
    (dl / "story.epub.part").write_bytes(b"PK")
    (dl / ".hidden.epub").write_bytes(b"")
    rows = find(lib, dl)
    assert [(r.path.name, r.kind, r.ticked) for r in rows] == [("empty.epub", SKIP, False), ("junk.epub", SKIP, False)]
    assert rows[0].note == "doesn't open as an EPUB (still downloading?)"


def test_older_downloads_of_one_book_come_unticked(tmp_path):
    lib, dl = folders(tmp_path)
    first = make_toc_epub(dl / "a.epub", OLD, **JANE)
    make_toc_epub(dl / "b.epub", NEWER, **JANE)
    os.utime(first, (1_000_000, 1_000_000))
    rows = find(lib, dl)
    assert [(r.path.name, r.ticked, r.note) for r in rows] == [
        ("a.epub", False, "older download of the same book"),
        ("b.epub", True, "new book"),
    ]


def test_a_download_matching_two_books_is_skipped(tmp_path):
    lib, dl = folders(tmp_path)
    book = cleaned(lib)
    shutil.copy(book, lib / "Long Road copy.epub")
    make_toc_epub(dl / "new.epub", NEWER, **JANE)
    [row] = find(lib, dl)
    assert (row.kind, row.ticked, row.note) == (SKIP, False, "matches 2 books; use d on the right one")


def test_the_library_is_never_its_own_downloads_folder(tmp_path):
    lib, _ = folders(tmp_path)
    (lib / "sub").mkdir()
    for folder in (lib, lib / "sub"):
        with pytest.raises(ValueError):
            find_downloads(folder, lib, [])


def test_a_download_older_than_the_last_clean_comes_unticked(tmp_path):
    """d leaves its download behind: the next i must not clean it again over the newer book."""
    lib, dl = folders(tmp_path)
    cleaned(lib)
    used = make_toc_epub(dl / "used.epub", NEWER, **JANE)
    os.utime(used, (1_000_000, 1_000_000))
    [row] = find(lib, dl)
    assert (row.kind, row.ticked, row.note) == (
        UPDATE,
        False,
        "replaces Long Road (downloaded before your last clean of it)",
    )


def test_logs_of_stories_with_no_download_are_not_read(tmp_path, monkeypatch):
    lib, dl = folders(tmp_path)
    cleaned(lib, name="Other.epub", title="Other", author="Jo")
    (lib / "Other.epub").unlink()  # only its original and log are left in old/
    make_toc_epub(dl / "new.epub", NEWER, **JANE)
    read = []
    monkeypatch.setattr(downloads, "cleaned", lambda log: read.append(log) or True)
    [row] = find(lib, dl)
    assert row.kind == NEW and read == []


SITED = {"title": "Long Road | Light Novel World", "author": "Jane Doe"}


def test_a_site_name_cleaned_from_the_title_does_not_hide_the_next_download(tmp_path):
    lib, dl = folders(tmp_path)
    book = cleaned(lib, **SITED)  # the default fix takes the site name out of the title
    assert list_books(lib)[0].meta.title == "Long Road"
    make_toc_epub(dl / "long-road-new.epub", NEWER, **SITED)
    [row] = find(lib, dl)
    assert (row.kind, row.target, row.ticked) == (UPDATE, book, True)


def test_a_missing_series_is_offered_but_not_ticked(tmp_path):
    lib, dl = folders(tmp_path)
    book = make_toc_epub(lib / "Long Road.epub", OLD, series="Roads", series_index="1", **JANE)
    make_toc_epub(dl / "new.epub", NEWER, **JANE)
    [row] = find(lib, dl)
    assert (row.kind, row.target, row.ticked) == (UPDATE, book, False)
    assert "series" in row.note


def test_a_different_series_is_another_book(tmp_path):
    lib, dl = folders(tmp_path)
    make_toc_epub(lib / "Long Road.epub", OLD, series="Roads", series_index="1", **JANE)
    make_toc_epub(dl / "new.epub", NEWER, series="Rivers", series_index="1", **JANE)
    [row] = find(lib, dl)
    assert row.kind == NEW


def retitle(path, **changes):
    book = EpubBook(path)
    report = session.save_metadata_in_library(path, book, replace(read_metadata(book), **changes), file_stamp(path))
    assert report.level == "information", report.text


def test_a_title_you_changed_still_matches_the_next_download(tmp_path):
    lib, dl = folders(tmp_path)
    book = cleaned(lib)
    retitle(book, title="My Road")
    make_toc_epub(dl / "new.epub", NEWER, **JANE)  # still calls itself "Long Road"
    [row] = find(lib, dl)
    assert (row.kind, row.target, row.ticked) == (UPDATE, book, True)


def test_another_story_saved_over_a_book_does_not_inherit_its_history(tmp_path):
    lib, dl = folders(tmp_path)
    book = cleaned(lib)
    make_toc_epub(book, OLD, title="Short Lane", author="Al Smith")  # a different story, same file name
    make_toc_epub(dl / "new.epub", NEWER, **JANE)
    [row] = find(lib, dl)
    assert row.kind == FROM_OLD  # a book of its own again: never offered in place of Short Lane
