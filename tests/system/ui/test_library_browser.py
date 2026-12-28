"""The library browser and folder prompt, driven headlessly."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from textual.widgets import DataTable, Input, Label, Select, Static, TextArea

from samples import make_chapters_epub, make_meta_epub
from sift.device.reader import KOBO_ENV
from sift.epub.book import EpubBook
from sift.epub.metadata import apply_metadata, read_metadata, with_changes
from sift.epub.writer import write_epub
from sift.files.settings import get_library, get_setting, load_defaults
from sift.tui.batch import BatchScreen, ReportScreen
from sift.tui.library import MARK, LibraryApp, PathScreen
from sift.tui.metadata import MetadataApp, MetadataScreen
from sift.tui.paths import PathSuggester
from sift.tui.rename import RenameScreen
from sift.tui.send import SendScreen
from sift.tui.settings import SettingsScreen
from sift.tui.split import ChapterTable, SplitScreen
from uihelp import header, messages, settle


def make_library(root: Path) -> Path:
    lib = root / "Books"
    (lib / "old").mkdir(parents=True)
    for name in ("Zeta.epub", "alpha.epub", "Done.epub"):
        (lib / name).write_bytes(b"x" * 1000)
    (lib / "old" / "Done.epub").write_bytes(b"x")
    (lib / "old" / "Done.epub.changes.json").write_text('{"applied": []}', "utf-8")
    return lib


async def test_first_run_asks_for_folder_and_remembers_it(tmp_path):
    lib = make_library(tmp_path)
    app = LibraryApp(None)
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.pause()
        assert isinstance(app.screen, PathScreen)
        box = app.screen.query_one(Input)
        box.value = str(tmp_path / "missing")
        await pilot.press("enter")
        await pilot.pause()
        assert "Not a folder" in str(app.screen.query_one("#error", Label).render())
        box.value = str(lib)
        await pilot.press("enter")
        await pilot.pause()
        table = app.query_one(DataTable)
        names = [Path(k.value).name for k in table.rows]
        assert names == ["alpha.epub", "Done.epub", "Zeta.epub"]
        assert table.get_row_at(1)[7] == "cleaned"
        assert header(app).endswith("| alpha")
        assert str(table.get_row_at(0)[1]) == "alpha"  # unreadable book: title from the file name
        await pilot.press("down", "enter")  # open the second book: it isn't a real EPUB
        await settle(pilot)
        assert any("Could not open Done:" in m for m in messages(app))
        assert app.screen is app.screen_stack[0]  # back in the library, nothing changed
    assert get_library() == lib.resolve()


async def test_cancel_first_prompt_quits(tmp_path):
    app = LibraryApp(None)
    async with app.run_test() as pilot:
        await pilot.press("escape")
        await pilot.pause()
    assert app.return_value is None


async def test_change_folder_and_quit(tmp_path):
    lib = make_library(tmp_path)
    other = tmp_path / "Other"
    other.mkdir()
    app = LibraryApp(lib, message="Cleaned alpha.epub")
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.pause()
        assert app.query_one(DataTable).row_count == 3
        await pilot.press("c")
        await pilot.pause()
        box = app.screen.query_one(Input)
        assert box.value == str(lib)  # prefilled with the current folder
        box.value = str(other)
        await pilot.press("enter")
        await pilot.pause()
        assert app.query_one(DataTable).row_count == 0
        assert "No EPUB files" in str(app.query_one("#empty").render())
        await pilot.press("q")
    assert app.return_value is None
    assert get_library() == other.resolve()


async def test_path_suggester_completes_folders(tmp_path):
    (tmp_path / "Books").mkdir()
    (tmp_path / "Bookmarks").mkdir()
    (tmp_path / "notes.txt").write_text("x")
    s = PathSuggester()
    assert await s.get_suggestion(str(tmp_path / "Bookm")) == str(tmp_path / "Bookmarks") + "/"
    assert await s.get_suggestion(str(tmp_path / "Books")) is None  # already complete
    assert await s.get_suggestion(str(tmp_path / "no")) is None


async def test_edit_metadata_in_library(tmp_path):
    lib = tmp_path / "Books"
    lib.mkdir()
    original = make_meta_epub(lib / "Story.epub").read_bytes()
    app = LibraryApp(lib)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        await pilot.press("m")
        await pilot.pause()
        assert isinstance(app.screen, MetadataScreen)
        app.screen.query_one("#f-title", Input).value = "Better Title"
        await pilot.press("ctrl+s")
        await pilot.pause()
        assert not isinstance(app.screen, MetadataScreen)
        await pilot.press("q")
    assert read_metadata(EpubBook(lib / "Story.epub")).title == "Better Title"
    assert (lib / "old" / "Story.epub").read_bytes() == original
    log = json.loads((lib / "old" / "Story.epub.changes.json").read_text())
    assert log["kind"] == "metadata" and log["metadata"] == ["title: Old Title → Better Title"]
    assert sorted(p.name for p in lib.iterdir()) == ["Story.epub", "old"]


async def test_metadata_form_errors_and_cancel(tmp_path):
    meta = read_metadata(EpubBook(make_meta_epub(tmp_path / "b.epub")))
    app = MetadataApp(meta, "b.epub")
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        form = app.screen
        assert form.query_one("#f-authors", Input).value == "Jane Doe"
        assert form.query_one("#f-series_index", Input).value == "2"
        form.query_one("#f-series_index", Input).value = "two"
        await pilot.press("enter")  # Enter in a field saves too
        await pilot.pause()
        assert "Series number" in str(form.query_one("#meta-error", Label).render())
        assert app.screen is form  # still open
        await pilot.press("escape")
        await pilot.pause()
    assert app.return_value is None


async def test_metadata_form_saves_description_and_tags(tmp_path):
    meta = read_metadata(EpubBook(make_meta_epub(tmp_path / "b.epub")))
    app = MetadataApp(meta, "b.epub")
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        app.screen.query_one("#f-tags", Input).value = "Sci-fi, Space"
        app.screen.query_one("#description", TextArea).text = "Two lines.\nOf text."
        await pilot.click("#save")
        await pilot.pause()
    new = app.return_value
    assert new.subjects == ["Sci-fi", "Space"]
    assert new.description == "Two lines.\nOf text."


def make_meta_library(root: Path) -> Path:
    """Three readable books with different titles, authors and series."""
    lib = root / "Books"
    lib.mkdir()
    for name, values in {
        "b.epub": {"title": "Zebra Tales", "authors": "Amy Zed", "series": "Saga", "series_index": "2"},
        "c.epub": {"title": "Apple Days", "authors": "Bob Young", "series": "Saga", "series_index": "1"},
        "a.epub": {"title": "Middle Way", "authors": "", "series": "", "series_index": ""},
    }.items():
        book = EpubBook(make_meta_epub(root / name))
        apply_metadata(book, with_changes(read_metadata(book), values))
        write_epub(book, lib / name)
    return lib


def column(app, index: int) -> list[str]:
    table = app.query_one(DataTable)
    return [str(table.get_row_at(i)[index]) for i in range(table.row_count)]


async def test_columns_sort_and_search(tmp_path):
    lib = make_meta_library(tmp_path)
    app = LibraryApp(lib)
    async with app.run_test(size=(150, 30)) as pilot:
        await pilot.pause()
        assert column(app, 1) == ["Apple Days", "Middle Way", "Zebra Tales"]  # sorted by title
        assert column(app, 3) == ["Saga #1", "", "Saga #2"]
        await pilot.press("o")  # author: books without one go last
        assert column(app, 2) == ["Amy Zed", "Bob Young", ""]
        await pilot.press("o")  # series, then number
        assert column(app, 1) == ["Apple Days", "Zebra Tales", "Middle Way"]
        await pilot.press("slash")
        await pilot.press(*"saga 2")
        await pilot.pause()
        assert column(app, 1) == ["Zebra Tales"]
        assert "1 of 3 books" in header(app)
        await pilot.press("escape")
        await pilot.pause()
        assert len(column(app, 1)) == 3
        await pilot.press("q")
    assert get_setting("library_sort") == "series"  # remembered for next time


async def test_split_in_library(tmp_path):
    lib = tmp_path / "Books"
    lib.mkdir()
    original = make_chapters_epub(lib / "Long Road.epub", n=12).read_bytes()
    app = LibraryApp(lib)
    async with app.run_test(size=(150, 40)) as pilot:
        await pilot.pause()
        await pilot.press("v")
        await pilot.pause()
        screen = app.screen
        assert isinstance(screen, SplitScreen)
        ranges = screen.query_one("#ranges", TextArea)
        ranges.text = "1-4, 9-2"
        await pilot.pause()
        assert "backwards" in str(screen.query_one("#preview").render())
        await pilot.press("ctrl+s")  # invalid: stays open
        assert app.screen is screen
        ranges.text = ""
        table = screen.query_one(ChapterTable)
        table.focus()
        await pilot.press("down", "enter")  # row 1 = chapter 1 (row 0 is the front matter)
        for _ in range(5):
            await pilot.press("down")
        await pilot.press("enter")  # chapter 6 closes the range
        await pilot.press("down", "enter")  # chapter 7 starts the next one
        await pilot.pause()
        assert ranges.text == "1-6\n7-"
        preview = str(screen.query_one("#preview").render())
        assert "Long Road Vol. 1" in preview and "ch. 7-12" in preview
        await pilot.press("ctrl+s")
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert [Path(k.value).name for k in app.query_one(DataTable).rows] == [
            "Long Road Vol. 1.epub",
            "Long Road Vol. 2.epub",
        ]
        assert column(app, 3) == ["Long Road #1", "Long Road #2"]
        await pilot.press("q")
    assert (lib / "old" / "Long Road.epub").read_bytes() == original
    assert sorted(p.name for p in lib.iterdir()) == ["Long Road Vol. 1.epub", "Long Road Vol. 2.epub", "old"]


async def test_send_to_kobo_from_library(tmp_path, monkeypatch):
    lib = make_meta_library(tmp_path)
    root = tmp_path / "KOBOeReader"
    monkeypatch.setenv(KOBO_ENV, str(root))
    ejected = []
    monkeypatch.setattr("sift.session.sending.eject", lambda k: ejected.append(k) or (True, "KOBOeReader ejected."))
    app = LibraryApp(lib)
    async with app.run_test(size=(150, 30)) as pilot:
        await pilot.pause()
        await pilot.press("k")  # no .kobo folder yet: not plugged in
        await pilot.pause()
        assert not isinstance(app.screen, SendScreen)
        (root / ".kobo").mkdir(parents=True)
        await pilot.press("k")
        await pilot.pause()
        assert isinstance(app.screen, SendScreen)
        await pilot.click("#kepub")
        await app.workers.wait_for_complete()
        await pilot.pause()
        await pilot.press("q")
    assert (root / "c.kepub.epub").exists()  # "Apple Days" was highlighted
    assert [k.root for k in ejected] == [root]


async def test_mark_batch_rename_and_settings(tmp_path):
    lib = make_meta_library(tmp_path)
    app = LibraryApp(lib)
    async with app.run_test(size=(150, 40)) as pilot:
        await pilot.pause()
        await pilot.press("space", "space")  # mark the first two (the cursor moves down)
        assert column(app, 0) == [MARK, MARK, ""]
        assert "2 marked" in header(app)
        await pilot.press("a")  # mark all
        assert column(app, 0) == [MARK, MARK, MARK]
        await pilot.press("a")  # all marked: clear
        assert column(app, 0) == ["", "", ""]
        app.query_one(DataTable).move_cursor(row=0)
        await pilot.press("space")

        await pilot.press("n")  # rename the marked book
        await pilot.pause()
        assert isinstance(app.screen, RenameScreen)
        app.screen.query_one(Input).value = "{author} - {title}"
        await pilot.pause()
        assert "-> Bob Young - Apple Days\n" in str(app.screen.query_one("#preview").render())
        await pilot.press("enter")
        await pilot.pause()
        assert (lib / "Bob Young - Apple Days.epub").exists()
        assert column(app, 0)[0] == MARK  # still marked after renaming

        await pilot.press("s")
        await pilot.pause()
        assert isinstance(app.screen, SettingsScreen)
        assert app.screen.query_one("#rename", Input).value == "{author} - {title}"  # saved by the rename
        app.screen.query_one("#format", Select).value = "kepub"
        await pilot.press("ctrl+s")
        await pilot.pause()

        await pilot.press("b")
        await pilot.pause()
        assert isinstance(app.screen, BatchScreen)
        await pilot.press("enter")  # KEPUB is now the focused default: the batch runs in the app
        await settle(pilot)
        assert isinstance(app.screen, ReportScreen)
        report = str(app.screen.query_one("#report-text", Static).render())
        assert "Bob Young - Apple Days \u00b7 KEPUB" in report and ".kepub.epub" not in report  # suffix hidden
        await pilot.press("enter")
        await pilot.pause()
        assert app.screen is app.screen_stack[0] and column(app, 0) == ["", "", ""]  # marks cleared
    assert (lib / "Bob Young - Apple Days.kepub.epub").exists() and (
        lib / "old" / "Bob Young - Apple Days.epub"
    ).exists()
    assert load_defaults().format == "kepub"


async def test_send_marked_books_to_kobo(tmp_path, monkeypatch):
    lib = make_meta_library(tmp_path)
    root = tmp_path / "KOBOeReader"
    (root / ".kobo").mkdir(parents=True)
    monkeypatch.setenv(KOBO_ENV, str(root))
    ejected = []
    monkeypatch.setattr("sift.session.sending.eject", lambda k: ejected.append(k) or (True, "ejected"))
    app = LibraryApp(lib)
    async with app.run_test(size=(150, 30)) as pilot:
        await pilot.pause()
        await pilot.press("a", "k")
        await pilot.pause()
        assert "3 books" in str(app.screen.query_one(Label).render())
        await pilot.click("#epub")
        await app.workers.wait_for_complete()
        await pilot.pause()
        await pilot.press("q")
    assert sorted(p.name for p in root.glob("*.epub")) == ["a.epub", "b.epub", "c.epub"]
    assert len(ejected) == 1  # once, at the end


async def test_report_screen(tmp_path):
    lib = make_meta_library(tmp_path)
    app = LibraryApp(lib)
    async with app.run_test(size=(150, 30)) as pilot:
        await pilot.pause()
        app.push_screen(
            ReportScreen("Batch done: 2 cleaned.", ["OK      a.epub: Applied 3 fix(es)", "-       b.epub: nothing"])
        )
        await pilot.pause()
        assert isinstance(app.screen, ReportScreen)
        assert "nothing" in str(app.screen.query_one("#report-text", Static).render())
        await pilot.press("enter")
        await pilot.pause()
        assert not isinstance(app.screen, ReportScreen)


async def test_a_kept_copy_is_a_note_not_a_failure(tmp_path, monkeypatch):
    lib = make_meta_library(tmp_path)
    root = tmp_path / "KOBOeReader"
    (root / ".kobo").mkdir(parents=True)
    monkeypatch.setenv(KOBO_ENV, str(root))
    monkeypatch.setattr("sift.session.sending.eject", lambda k: (True, "ejected."))
    monkeypatch.setattr(
        "sift.session.sending.send", lambda p, k, as_kepub, **where: (root / "New.kepub.epub", False, root / "Old.epub")
    )
    app = LibraryApp(lib)
    shown = []
    async with app.run_test(size=(150, 30)) as pilot:
        monkeypatch.setattr(app, "notify", lambda message, **kw: shown.append((message, kw.get("severity"))))
        await pilot.pause()
        await pilot.press("k")
        await pilot.pause()
        await pilot.click("#kepub")
        await app.workers.wait_for_complete()
        await pilot.pause()
        await pilot.press("q")
    message, severity = shown[-1]
    assert "stays there too" in message and "Failed" not in message and severity == "information"
    assert "can't tell" in message  # this fake Kobo has no reading database


async def test_send_checkbox_only_promises_what_will_happen(tmp_path):
    from textual.app import App
    from textual.widgets import Checkbox

    from sift.device.reader import FOLDER, POCKETBOOK, Reader
    from sift.files.settings import Defaults

    kobo, pocketbook, folder = (
        Reader(tmp_path, "Kobo"),
        Reader(tmp_path, "PB", POCKETBOOK),
        Reader(tmp_path, "Sync", FOLDER),
    )
    for target, eject, kepub, label in (
        (kobo, True, False, "Copy to Kobo and eject it"),
        (kobo, False, False, "Copy to Kobo"),
        (kobo, True, True, "Copy to Kobo as KEPUB and eject it"),  # the copy's format follows your settings
        (pocketbook, True, True, "Copy to PB and eject it"),  # KEPUB is for Kobos only
        (folder, True, True, "Copy to Sync"),  # a folder is never ejected
    ):
        screen = BatchScreen([tmp_path / "a.epub"], Defaults(eject=eject, kobo_as_kepub=kepub), target)

        class Host(App):
            def on_mount(self):
                self.push_screen(screen)

        app = Host()
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            assert str(app.screen.query_one("#send-copy", Checkbox).label) == label


@pytest.mark.parametrize(
    "fake, start, expected",
    [
        ("split_in_library", "split", "Split failed, nothing was changed: ValueError('boom')"),
        ("join_in_library", "join", "Join failed, nothing was changed: ValueError('boom')"),
        ("send_books", "send", "Copying to Kobo stopped: ValueError('boom')"),
    ],
)
async def test_a_job_that_raises_is_reported_and_leaves_the_library_usable(
    tmp_path, monkeypatch, fake, start, expected
):
    def boom(*args):
        raise ValueError("boom")

    monkeypatch.setattr(f"sift.tui.library.{fake}", boom)
    lib = make_meta_library(tmp_path)
    book = next(lib.glob("*.epub"))
    app = LibraryApp(lib)
    async with app.run_test(size=(150, 30)) as pilot:
        await pilot.pause()
        if start == "split":
            app._start_split(book, None, None, SimpleNamespace(volumes=[], pattern=""), (0, 0))
        elif start == "join":
            app._start_join(SimpleNamespace(parts=[]), "T", {})
        else:
            app._start_send([book], SimpleNamespace(name="Kobo"), SimpleNamespace(as_kepub=False, eject=False))
        await settle(pilot)
        assert expected in messages(app) and app.screen is app.screen_stack[0]
        await pilot.press("q")
