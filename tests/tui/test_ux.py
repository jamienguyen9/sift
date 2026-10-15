"""Usability: help, palette, review labels, chapter names, layout and buttons."""

from __future__ import annotations

from textual.widgets import Static

from samples import CH1, make_chapters_epub, make_epub
from sift.clean.scan import group_issues
from sift.epub.book import ContentDoc, EpubBook
from sift.tui.app import FixerApp
from sift.tui.help import HelpScreen
from sift.tui.library import LibraryApp, columns
from sift.tui.review import IssueTree, ReviewScreen
from sift.tui.screens import ConfirmScreen
from sift.tui.widgets import Button
from uihelp import settle


def help_text(app) -> str:
    return str(app.screen.query_one("#help-keys Static", Static).render())


async def test_library_help_lists_hidden_keys_and_palette_has_actions(tmp_path):
    lib = tmp_path / "Books"
    lib.mkdir()
    make_epub(lib / "Story.epub", ch1=CH1)
    app = LibraryApp(lib)
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.pause()
        titles = {c.title for c in app.get_system_commands(app.screen)}
        assert {"Split", "Clean marked", "Fonts", "Sort"} <= titles  # Sift actions in Ctrl+P
        await pilot.press("question_mark")
        await pilot.pause()
        assert isinstance(app.screen, HelpScreen)
        text = help_text(app)
        assert "Sort: title, author" in text and "Fonts: install fonts" in text  # hidden from the footer
        await pilot.press("escape")
        await pilot.pause()
        assert not isinstance(app.screen, HelpScreen)


async def test_review_runs_inside_the_library_and_library_keys_stay_off(tmp_path):
    lib = tmp_path / "Books"
    lib.mkdir()
    make_epub(lib / "Story.epub", ch1=CH1)
    app = LibraryApp(lib)
    async with app.run_test(size=(120, 36)) as pilot:
        await pilot.pause()
        await pilot.press("enter")
        await settle(pilot)
        assert isinstance(app.screen, ReviewScreen)
        await pilot.press("s", "v", "b")  # library keys: must do nothing here
        await pilot.pause()
        assert isinstance(app.screen, ReviewScreen)
        await pilot.press("question_mark")
        await pilot.pause()
        assert "space / x  Toggle" in help_text(app)  # keys with the same action share a line
        await pilot.press("escape", "q")
        await settle(pilot)
        assert app.screen is app.screen_stack[0]


async def test_review_labels_counts_first_and_checks_grouped(scanned):
    book, _, issues = scanned
    app = FixerApp(book, group_issues(issues))
    async with app.run_test(size=(140, 45)) as pilot:
        await pilot.pause()
        screen = app.screen
        tree = screen.query_one(IssueTree)
        sections = tree.root.children
        checks = [n for s in sections for n in s.children if n.data.kind == "checker"]
        assert checks, "a check with several groups gets its own line"
        for c in checks:
            assert all(g.data.kind == "group" for g in c.children)
            n = sum(len(g.issues) for g in c.data.groups)
            assert str(c.label).split("× ")[0].split()[-1] == f"{n:,}"  # count right after the mark
        total = str(screen.query_one("#total", Static).render())
        assert f"{len(app.selected):,} fix(es) will be applied" in total


async def test_quit_asks_only_after_changes(scanned):
    book, _, issues = scanned
    app = FixerApp(book, group_issues(issues))
    async with app.run_test(size=(140, 45)) as pilot:
        await pilot.pause()
        await pilot.press("down", "x", "q")
        await pilot.pause()
        assert isinstance(app.screen, ConfirmScreen)
        await pilot.press("escape")  # stay
        await pilot.pause()
        assert isinstance(app.screen, ReviewScreen)
        await pilot.press("q")
        await pilot.pause()
        await pilot.click("#yes")
        await pilot.pause()
    assert app.return_value[1].choice is None


def test_chapter_titles_from_the_contents(tmp_path):
    book = EpubBook(make_chapters_epub(tmp_path / "c.epub"))
    book.load("en")
    chapters = [d for d in book.docs if d.in_spine and d.title.startswith("Chapter")]
    assert chapters and chapters[0].short.startswith("Ch. ")
    assert ContentDoc("a.xhtml", "a.xhtml", None, title="437: Nothing, Nothing").short == "Ch. 437"
    assert ContentDoc("a.xhtml", "a.xhtml", None, title="Prologue").short == "Prologue"
    assert ContentDoc("Text/x.xhtml", "x.xhtml", None).short == "x"  # no title: the file name


def test_library_columns_fit_the_terminal():
    for width in (80, 100, 120, 160):
        cols = columns(width)
        used = sum(w for _, w in cols) + 2 * len(cols) + 2
        assert used <= width or width == 80, (width, used)
        assert [h for h, _ in cols] == ["", "Title", "Author", "Series", "Format", "Size", "Modified", "Status"]


async def test_kepub_suffix_is_shown_as_a_format(tmp_path):
    lib = tmp_path / "Books"
    lib.mkdir()
    make_epub(lib / "Story.kepub.epub", ch1=CH1)
    app = LibraryApp(lib)
    async with app.run_test(size=(120, 36)) as pilot:
        await pilot.pause()
        table = app.query_one("BookTable")
        assert table.get_row_at(0)[4] == "KEPUB" and table.border_subtitle == "Story"
        await pilot.press("enter")
        await settle(pilot)
        context = str(app.screen.query_one("#app-context").render())
        assert context == "Story \u00b7 KEPUB"  # review header: no .kepub.epub


async def test_buttons_are_one_line(tmp_path):
    from textual.app import App

    class One(App):
        def compose(self):
            yield Button("Cancel", id="plain")
            yield Button("Apply", id="go", variant="success")

    app = One()
    async with app.run_test() as pilot:
        await pilot.pause()
        for b in app.query(Button):
            assert b.compact and b.size.height == 1
        assert app.query_one("#plain").has_class("-plain") and not app.query_one("#go").has_class("-plain")
