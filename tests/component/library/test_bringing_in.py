"""Bringing in downloads: updates repeat the last clean, new books get the default fixes, failures change nothing."""

from __future__ import annotations

import os
import shutil

from samples import make_toc_epub
from sift.epub.book import EpubBook
from sift.files.library import OLD_DIR, list_books
from sift.session import (
    FROM_OLD,
    NEW,
    UPDATE,
    BatchRequest,
    BringRequest,
    Cancelled,
    ScanOptions,
    bring_in,
    cleaned,
    find_downloads,
    run_batch,
)

OPTS = ScanOptions(no_spelling=True)
CH1 = "<h1>Chapter 1</h1><p>He waited... and waited.</p>"
CH2 = "<h1>Chapter 2</h1><p>Dawn came... at last.</p>"
CH3 = "<h1>Chapter 3</h1><p>Night fell... again.</p>"
JANE = {"title": "Long Road", "author": "Jane Doe"}


def folders(tmp_path):
    lib, dl = tmp_path / "Books", tmp_path / "Downloads"
    lib.mkdir()
    dl.mkdir()
    return lib, dl


def first_clean(lib, name="Long Road.epub"):
    """A library book cleaned once with the ellipsis fix left out, so a repeat of that decision shows."""
    book = make_toc_epub(lib / name, [CH1], **JANE)
    run_batch(BatchRequest([book], "epub", False, False, False, skip=["ellipsis"]), OPTS)
    return lib / name


def texts(path):
    book = EpubBook(path)
    book.load("en")
    return [p.text for p in book.paragraphs()][1::2]


def bring(lib, dl, fmt="epub", progress=None):
    rows = [r for r in find_downloads(dl, lib, list_books(lib)) if r.ticked]
    req = BringRequest(rows, fmt, False, False)
    return bring_in(req, lib, OPTS, progress) if progress else bring_in(req, lib, OPTS)


def test_an_update_replaces_the_book_and_repeats_the_last_clean(tmp_path):
    lib, dl = folders(tmp_path)
    book = first_clean(lib)
    make_toc_epub(dl / "long-road-new.epub", [CH1, CH2], **JANE)
    summary, lines = bring(lib, dl)
    assert summary == "Downloads done: 1 updated."
    assert texts(book) == ["He waited... and waited.", "Dawn came… at last."]  # left out last time: still out
    assert list(dl.iterdir()) == []
    assert (lib / OLD_DIR / "long-road-new.epub").is_file()
    assert any("replaced the older copy" in line for line in lines)


def test_bringing_in_a_story_twice_finds_this_cleans_log(tmp_path):
    lib, dl = folders(tmp_path)
    first_clean(lib)
    make_toc_epub(dl / "a.epub", [CH1, CH2], **JANE)
    bring(lib, dl)
    make_toc_epub(dl / "b.epub", [CH1, CH2, CH3], **JANE)
    [row] = find_downloads(dl, lib, list_books(lib))
    assert row.kind == UPDATE and row.log is not None and cleaned(row.log)
    bring(lib, dl)
    assert texts(lib / "Long Road.epub") == ["He waited... and waited.", "Dawn came… at last.", "Night fell… again."]


def test_a_story_from_old_comes_in_as_a_new_book_cleaned_like_last_time(tmp_path):
    lib, dl = folders(tmp_path)
    whole = first_clean(lib)
    shutil.move(whole, lib / OLD_DIR / "Long Road (2).epub")  # split into volumes: the whole book went to old/
    make_toc_epub(dl / "long-road.epub", [CH1, CH2], **JANE)
    [row] = find_downloads(dl, lib, list_books(lib))
    assert row.kind == FROM_OLD
    summary, _ = bring(lib, dl)
    assert summary == "Downloads done: 1 new."
    assert texts(lib / "long-road.epub") == ["He waited... and waited.", "Dawn came… at last."]
    assert (lib / OLD_DIR / "long-road.epub").is_file() and (lib / OLD_DIR / "long-road.epub.changes.json").is_file()


def test_a_new_book_is_cleaned_with_the_default_fixes_in_the_chosen_format(tmp_path):
    lib, dl = folders(tmp_path)
    make_toc_epub(dl / "story.epub", [CH1], title="Story", author="Jo")
    [row] = find_downloads(dl, lib, [])
    assert row.kind == NEW
    summary, _ = bring(lib, dl, fmt="kepub")
    assert summary == "Downloads done: 1 new."
    assert texts(lib / "story.kepub.epub") == ["He waited… and waited."]
    assert list(dl.iterdir()) == []


def test_a_download_that_shares_no_text_fails_and_stays(tmp_path):
    lib, dl = folders(tmp_path)
    book = first_clean(lib)
    before = book.read_bytes()
    other = make_toc_epub(dl / "same-title.epub", ["<h1>Chapter 1</h1><p>A different story entirely.</p>"], **JANE)
    summary, lines = bring(lib, dl)
    assert summary == "Downloads done: 1 failed."
    assert other.is_file() and book.read_bytes() == before
    assert any(line.startswith("FAILED") and "Downloads" in line for line in lines)


def test_a_library_book_changed_meanwhile_is_not_replaced(tmp_path):
    lib, dl = folders(tmp_path)
    book = first_clean(lib)
    new = make_toc_epub(dl / "new.epub", [CH1, CH2], **JANE)
    rows = find_downloads(dl, lib, list_books(lib))
    os.utime(book, (1_000_000, 1_000_000))  # another program saved it after the dialog opened
    summary, _ = bring_in(BringRequest(rows, "epub", False, False), lib, OPTS)
    assert summary == "Downloads done: 1 failed."
    assert new.is_file() and texts(book) == ["He waited... and waited."]


def test_taken_names_get_unique_ones(tmp_path):
    lib, dl = folders(tmp_path)
    (lib / OLD_DIR).mkdir()
    mine = make_toc_epub(lib / "story.epub", [CH1], title="Other", author="Someone")
    kept = make_toc_epub(lib / OLD_DIR / "story.epub", [CH2], title="Older", author="Someone")
    mine_bytes, kept_bytes = mine.read_bytes(), kept.read_bytes()
    make_toc_epub(dl / "story.epub", [CH3], title="Story", author="Jo")
    summary, _ = bring(lib, dl)
    assert summary == "Downloads done: 1 new."
    assert mine.read_bytes() == mine_bytes and kept.read_bytes() == kept_bytes
    assert texts(lib / "story (2).epub") == ["Night fell… again."]


def test_stopping_leaves_the_rest_in_downloads(tmp_path):
    lib, dl = folders(tmp_path)
    make_toc_epub(dl / "a.epub", [CH1], title="A", author="Jo")
    make_toc_epub(dl / "b.epub", [CH2], title="B", author="Jo")

    def progress(stage, done, total):
        if stage.startswith("Book 2 of 2"):
            raise Cancelled

    summary, lines = bring(lib, dl, progress=progress)
    assert summary == "Downloads done: 1 new, 1 stopped."
    assert [p.name for p in dl.iterdir()] == ["b.epub"]
    assert (lib / "a.epub").is_file()


def test_an_update_whose_download_cannot_be_moved_is_still_reported_done(tmp_path, monkeypatch):
    from sift import session

    lib, dl = folders(tmp_path)
    book = first_clean(lib)
    new = make_toc_epub(dl / "new.epub", [CH1, CH2], **JANE)
    real = session.move_to

    def stuck(src, folder, name=None):
        if folder.name == OLD_DIR and src.parent == dl:
            raise OSError("permission denied")
        return real(src, folder, name)

    monkeypatch.setattr(session, "move_to", stuck)
    summary, lines = bring(lib, dl)
    assert summary == "Downloads done: 1 updated."
    assert any("could not be moved" in line and "Downloads" in line for line in lines)
    assert new.is_file() and len(texts(book)) == 2


def test_a_new_book_that_fails_to_write_goes_back_to_downloads(tmp_path, monkeypatch):
    from sift import session

    lib, dl = folders(tmp_path)
    new = make_toc_epub(dl / "story.epub", [CH1], title="Story", author="Jo")

    def broken(*args):
        raise ValueError("odd character")

    monkeypatch.setattr(session, "apply_and_write", broken)
    summary, lines = bring(lib, dl)
    assert summary == "Downloads done: 1 failed."
    assert new.is_file() and not (lib / "story.epub").exists()
    assert any(line.startswith("FAILED") and "Downloads" in line for line in lines)


def test_a_kepub_made_without_kepubify_says_so(tmp_path, monkeypatch):
    lib, dl = folders(tmp_path)
    make_toc_epub(dl / "Long Road.epub", [CH1], **JANE)
    fake = tmp_path / "kepubify"
    fake.write_text("#!/bin/sh\necho broken >&2\nexit 1\n")  # installed, but it fails
    fake.chmod(0o755)
    monkeypatch.setattr(shutil, "which", lambda name: str(fake) if name == "kepubify" else None)
    _, lines = bring(lib, dl, fmt="kepub")
    assert lines[0].startswith("OK")
    assert "made with the built-in converter (kepubify failed: broken)" in lines[1]  # as a batch says it
