"""Cleaning books from the library browser: originals move to old/, batches, rename after cleaning."""

from __future__ import annotations

import json
import zipfile

from textual.widgets import Input

from samples import CH1, make_epub, make_toc_epub
from sift import cli, session
from sift.epub.book import EpubBook
from sift.files.settings import Defaults, get_library, save_defaults, set_library
from sift.session import BatchRequest
from sift.tui.library import LibraryApp
from sift.tui.paths import PathScreen
from sift.tui.review import ReviewScreen
from sift.tui.screens import ConfirmScreen
from uihelp import messages, settle


async def clean_in_library(lib, fmt="epub"):
    """Open the first book in the library app, apply the default fixes as fmt (None = quit)."""
    app = LibraryApp(lib)
    async with app.run_test(size=(120, 36)) as pilot:
        await pilot.pause()
        await pilot.press("enter")
        await settle(pilot)
        if isinstance(app.screen, ReviewScreen):
            if fmt is None:
                await pilot.press("q")
            else:
                await pilot.press("ctrl+a")
                await pilot.pause()
                await pilot.click(f"#{fmt}")
            await settle(pilot)
        assert app.screen is app.screen_stack[0]
        return messages(app)


async def test_library_clean_moves_original_to_old(tmp_path):
    lib = tmp_path / "Books"
    lib.mkdir()
    book = make_epub(lib / "Story.epub", ch1=CH1)
    original = book.read_bytes()
    notes = await clean_in_library(lib)
    assert (lib / "old" / "Story.epub").read_bytes() == original
    assert (lib / "Story.epub").read_bytes() != original  # cleaned copy in its place
    with zipfile.ZipFile(lib / "Story.epub") as zf:
        assert zf.testzip() is None
    log = json.loads((lib / "old" / "Story.epub.changes.json").read_text())
    assert log["applied"]
    assert sorted(p.name for p in lib.iterdir()) == ["Story.epub", "old"]  # no temp files left
    assert any("to Story \u00b7 EPUB. Original moved to old/." in n for n in notes)


async def test_library_kepub_and_no_changes(tmp_path):
    lib = tmp_path / "Books"
    lib.mkdir()
    make_epub(lib / "Story.epub", ch1=CH1)
    await clean_in_library(lib, None)  # user quits the review
    assert sorted(p.name for p in lib.iterdir()) == ["Story.epub"]  # untouched
    await clean_in_library(lib, "kepub")
    assert sorted(p.name for p in lib.iterdir()) == ["Story.kepub.epub", "old"]
    assert (lib / "old" / "Story.epub").exists()


async def test_library_bad_book_is_left_alone(tmp_path):
    lib = tmp_path / "Books"
    lib.mkdir()
    bad = lib / "Broken.epub"
    bad.write_text("not a zip")
    notes = await clean_in_library(lib)
    assert bad.read_text() == "not a zip" and not (lib / "old").exists()
    assert any("Could not open Broken:" in n for n in notes)


def test_dir_option_opens_library(tmp_path, monkeypatch):
    opened = []
    monkeypatch.setattr(LibraryApp, "run", lambda self: opened.append((self.folder, self.options.no_spelling)))
    assert cli.main(["library", str(tmp_path), "--no-spelling"]) == 0
    assert opened == [(tmp_path.resolve(), True)] and get_library() == tmp_path.resolve()


def test_forget_and_bad_dir(tmp_path, capsys):
    set_library(tmp_path)
    assert cli.main(["library", "--forget"]) == 0 and get_library() is None
    assert cli.main(["library", str(tmp_path / "nope")]) == 2


def test_batch_from_library(tmp_path):
    lib = tmp_path / "Books"
    lib.mkdir()
    good = make_epub(lib / "Story.epub", ch1=CH1)
    bad = lib / "Broken.epub"
    bad.write_text("not a zip")
    save_defaults(Defaults(rename_pattern="{title}[ by {author}]"))
    req = BatchRequest([good, bad], "epub", True, False, True)
    seen = []
    message, lines = session.run_batch(req, session.ScanOptions(), lambda *p: seen.append(p))
    assert message == "Batch done: 1 cleaned, 1 failed."
    assert lines[0].startswith("OK      Story \u00b7 EPUB") and lines[1].endswith("renamed to T")  # no author: left out
    assert lines[2].startswith("FAILED  Broken:")
    assert sorted(p.name for p in lib.iterdir()) == ["Broken.epub", "T.epub", "old"]
    assert sorted(p.name for p in (lib / "old").iterdir()) == ["T.epub", "T.epub.changes.json"]
    assert any(stage.startswith("Book 1 of 2: Story\n") for stage, *_ in seen)  # progress per book


def test_batch_reports_the_older_copy_it_moved(tmp_path):
    lib = tmp_path / "Books"
    lib.mkdir()
    story = make_epub(lib / "Story.epub", ch1=CH1)
    (lib / "Story.kepub.epub").write_bytes(b"older kepub")
    req = BatchRequest([story], "kepub", False, False, False)
    _, lines = session.run_batch(req, session.ScanOptions())
    assert any("the older Story \u00b7 KEPUB was moved to old/" in line for line in lines), lines
    assert (lib / "old" / "Story.kepub.epub").read_bytes() == b"older kepub"


async def test_rename_after_cleaning_in_library(tmp_path):
    lib = tmp_path / "Books"
    lib.mkdir()
    make_epub(lib / "story-scraped.epub", ch1=CH1)
    save_defaults(Defaults(rename_pattern="{author} - {title}", rename_after_clean=True))
    notes = await clean_in_library(lib)
    assert sorted(p.name for p in lib.iterdir()) == ["T.epub", "old"]
    assert any(n.endswith(" Renamed to T.") for n in notes)


async def test_library_update_from_a_newer_download(tmp_path):
    old = ["<h1>Chapter 1</h1><p>He waited... and waited.</p>"]
    lib, downloads = tmp_path / "Books", tmp_path / "Downloads"
    lib.mkdir()
    downloads.mkdir()
    make_toc_epub(lib / "Book.epub", old)
    await clean_in_library(lib)  # the first clean: original and its log go to old/
    new = make_toc_epub(downloads / "book-new.epub", old + ["<h1>Chapter 2</h1><p>Dawn came... at last.</p>"])
    app = LibraryApp(lib)
    async with app.run_test(size=(120, 36)) as pilot:
        await pilot.pause()
        await pilot.press("d")
        await pilot.pause()
        assert isinstance(app.screen, PathScreen)
        app.screen.query_one(Input).value = str(downloads / "nothing.txt")
        await pilot.press("enter")
        await pilot.pause()
        assert isinstance(app.screen, PathScreen)  # not an EPUB: asked again
        app.screen.query_one(Input).value = str(new)
        await pilot.press("enter")
        await settle(pilot)
        assert isinstance(app.screen, ReviewScreen)
        review = [i for gs in app.screen.s.sections.values() for g in gs for i in g.issues]
        assert {i.para.text for i in review} == {"Dawn came... at last."}  # only the new chapter
        await pilot.press("ctrl+a")
        await pilot.pause()
        await pilot.click("#epub")
        await settle(pilot)
        notes = messages(app)
    book = EpubBook(lib / "Book.epub")
    book.load("en")
    assert [p.text for p in book.paragraphs()][1::2] == ["He waited… and waited.", "Dawn came… at last."]
    assert sorted(p.name for p in (lib / "old").iterdir()) == [
        "Book (2).epub",  # the copy cleaned before
        "Book (2).epub.changes.json",
        "Book.epub",
        "Book.epub.changes.json",
    ]
    assert new.exists() and any(n.startswith("Repeated ") for n in notes)  # the download stays


def test_batch_can_skip_fixes(tmp_path):
    lib = tmp_path / "Books"
    lib.mkdir()
    story = make_epub(lib / "Story.epub", ch1=CH1)
    req = BatchRequest([story], "epub", False, False, False, skip=["repeat:the the", "nosuch"])
    _, lines = session.run_batch(req, session.ScanOptions(no_spelling=True))
    assert any("--skip nosuch matched nothing" in line for line in lines), lines
    log = json.loads((lib / "old" / "Story.epub.changes.json").read_text("utf-8"))["applied"]
    assert log and not [c for c in log if c["group"] == '"the the"']


async def test_the_update_dialog_completes_a_file_name(tmp_path):
    (tmp_path / "my-novel-newer.epub").touch()
    (tmp_path / "my-notes.txt").touch()
    app = LibraryApp(tmp_path)
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.pause()
        app.push_screen(PathScreen(None, "Newer download:", want_file=True))
        await pilot.pause()
        suggester = app.screen.query_one(Input).suggester
        assert await suggester.get_suggestion(f"{tmp_path}/my-") == f"{tmp_path}/my-novel-newer.epub"
        app.screen.dismiss(None)
        await pilot.pause()
        app.push_screen(PathScreen())  # asking for a folder: files are never offered
        await pilot.pause()
        assert await app.screen.query_one(Input).suggester.get_suggestion(f"{tmp_path}/my-") is None


async def test_restore_original_from_the_library(tmp_path):
    lib = tmp_path / "Books"
    lib.mkdir()
    original = make_epub(lib / "Story.epub", ch1=CH1).read_bytes()
    await clean_in_library(lib)
    app = LibraryApp(lib)
    async with app.run_test(size=(120, 36)) as pilot:
        await pilot.pause()
        await pilot.press("z")
        await pilot.pause()
        assert isinstance(app.screen, ConfirmScreen)
        await pilot.press("enter")  # the focused button is No
        await pilot.pause()
        assert (lib / "Story.epub").read_bytes() != original
        await pilot.press("z")
        await pilot.pause()
        await pilot.click("#yes")
        await settle(pilot)
        assert any("Restored" in m for m in messages(app))
        await pilot.press("z")  # nothing left to undo
        await pilot.pause()
        assert app.screen is app.screen_stack[0]
    assert (lib / "Story.epub").read_bytes() == original
