"""At 80x24 the dialogs still show what is needed to act."""

from __future__ import annotations

import re

from samples import CH1, make_chapters_epub, make_epub
from sift.epub.metadata import BookMeta
from sift.files.settings import Defaults, save_defaults
from sift.tui.app import FixerApp
from sift.tui.downloads import DownloadsScreen
from sift.tui.library import LibraryApp
from sift.tui.paths import PathScreen
from sift.tui.screens import ConfirmScreen, FormatScreen
from sift.tui.split import SplitScreen
from uihelp import messages, screen_text, settle

SMALL = (80, 24)


async def test_split_shows_its_preview_and_says_why_it_cannot_split(tmp_path):
    make_chapters_epub(tmp_path / "Long Road.epub", n=12)
    app = LibraryApp(tmp_path)
    async with app.run_test(size=SMALL) as pilot:
        await pilot.pause()
        await pilot.press("v")
        await settle(pilot)
        ranges = app.screen.query_one("#ranges")
        ranges.text = "9-2"
        await pilot.pause()
        assert "backwards" in screen_text(app)
        await pilot.press("ctrl+s")
        await pilot.pause()
        assert isinstance(app.screen, SplitScreen) and any("backwards" in m for m in messages(app))
        ranges.text = "1-6\n7-12"
        await pilot.pause()
        shown = screen_text(app)
        assert "Long Road Vol. 1" in shown and "Long Road Vol. 2" in shown and "Cancel" in shown


async def test_download_rows_show_their_whole_note(tmp_path):
    lib, downloads = tmp_path / "Books", tmp_path / "Downloads"
    lib.mkdir()
    downloads.mkdir()
    make_chapters_epub(lib / "Long Road.epub", n=3)  # never cleaned: its row carries the long note
    make_chapters_epub(downloads / "long-road-new.epub", n=4)
    for k in range(5):
        make_epub(downloads / f"other-{k}.epub", ch1=CH1)
    save_defaults(Defaults(downloads_folder=str(downloads), rename_pattern="{title}"))
    app = LibraryApp(lib)
    async with app.run_test(size=SMALL) as pilot:
        await pilot.pause()
        await pilot.press("i")
        await settle(pilot)
        assert isinstance(app.screen, DownloadsScreen)
        shown = " ".join(re.sub(r"[\u2500-\u259f]", " ", screen_text(app)).split())  # without borders
        assert "tick to replace it" in shown
        assert "Downloads move to old/." in shown and "Cancel" in shown and "Rename:" in shown


async def test_first_run_says_what_happens_to_originals(tmp_path):
    app = LibraryApp(None)
    async with app.run_test(size=SMALL) as pilot:
        await pilot.pause()
        assert isinstance(app.screen, PathScreen)
        assert "Originals move to old/." in screen_text(app)
        await pilot.press("enter")  # nothing typed
        await pilot.pause()
        assert "Type a folder" in screen_text(app)


async def test_apply_says_where_the_original_goes(tmp_path):
    make_epub(tmp_path / "Story.epub", ch1=CH1)
    for app, keys, says in (
        (LibraryApp(tmp_path), ("enter",), "moves to old/"),
        (FixerApp(src=tmp_path / "Story.epub"), (), "is not changed"),
    ):
        async with app.run_test(size=SMALL) as pilot:
            await pilot.pause()
            await pilot.press(*keys)
            await settle(pilot)
            await pilot.press("ctrl+a")
            await pilot.pause()
            assert isinstance(app.screen, FormatScreen)
            shown = " ".join(re.sub(r"[\u2500-\u259f]", " ", screen_text(app)).split())
            assert says in shown and "Cancel" in shown
            assert "repair page structure" not in shown or "some readers)" in shown


async def test_help_shows_the_keys_before_the_guide(tmp_path):
    make_epub(tmp_path / "Story.epub", ch1=CH1)
    app = LibraryApp(tmp_path)
    async with app.run_test(size=SMALL) as pilot:
        await pilot.pause()
        await pilot.press("question_mark")
        await pilot.pause()
        shown = screen_text(app)
        for what in ("Clean", "Mark", "Metadata", "Restore", "Split", "Join", "Downloads", "Send"):
            assert what in shown, what


async def test_the_total_is_never_cut_off(tmp_path):
    book = make_epub(tmp_path / "Story.epub", ch1=CH1)
    app = FixerApp(src=book)
    async with app.run_test(size=SMALL) as pilot:
        await pilot.pause()
        await settle(pilot)
        review = app.screen
        review.meta_edit = BookMeta(title="New")  # with repeats too: the longest form of the line
        review.s.replayed = set(review.selected)
        review.show_total()
        await pilot.pause()
        shown = " ".join(screen_text(app).split())
        assert "repeated) and metadata changes will be" in shown and "applied" in shown and "Quit" in shown


async def test_long_questions_wrap(tmp_path):
    make_epub(tmp_path / "Story.epub", ch1=CH1)
    app = LibraryApp(tmp_path)
    async with app.run_test(size=SMALL) as pilot:
        await pilot.pause()
        question = "This puts back old/A Rather Long Book Name.epub, as it was before the last clean, and keeps both."
        app.push_screen(ConfirmScreen(question))
        await pilot.pause()
        shown = " ".join(re.sub(r"[\u2500-\u259f]", " ", screen_text(app)).split())
        assert question in shown and "Yes" in shown


async def test_long_notes_wrap(tmp_path):
    make_epub(tmp_path / "Story.epub", ch1=CH1)
    app = LibraryApp(tmp_path)
    async with app.run_test(size=SMALL) as pilot:
        await pilot.pause()
        await pilot.press("s")
        await pilot.pause()
        app.screen.query_one("#cache-size").scroll_visible(animate=False)
        await pilot.pause()
        shown = " ".join(re.sub(r"[\u2500-\u259f]", " ", screen_text(app)).split())
        assert "treated as names or jargon (0 = off)." in shown
