"""Findings of the design audit, kept fixed."""

from __future__ import annotations

import io
from pathlib import Path

import pytest
from rich.console import Console

from samples import CH1, make_epub, make_meta_epub
from sift import cli, session
from sift.clean.apply import apply_fixes
from sift.clean.issues import Finding, Issue
from sift.clean.scan import scan
from sift.common.config import Config
from sift.epub.book import EpubBook
from sift.epub.metadata import read_metadata, with_changes
from sift.files import settings
from sift.files.settings import Defaults, set_library
from sift.session import edits
from sift.tui.batch import ReportScreen
from sift.tui.library import LibraryApp
from sift.tui.review import ReviewScreen
from sift.tui.widgets import Checkbox
from uihelp import settle

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src" / "sift"


def screen_text(app) -> str:
    """What the terminal shows, as plain text."""
    c = Console(width=app.size.width, height=app.size.height, file=io.StringIO(), record=True)
    c.print(app.screen._compositor.render_update(full=True))
    return c.export_text()


# UX-001: key hints in an 80-column terminal


async def test_footer_keys_show_in_an_80_column_terminal(tmp_path):
    make_epub(tmp_path / "Story.epub", ch1=CH1)
    app = LibraryApp(tmp_path)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        assert "? Help" in screen_text(app).splitlines()[-1]  # not a scrollbar where the keys should be
        await pilot.press("enter")
        await settle(pilot)
        assert isinstance(app.screen, ReviewScreen)
        assert "? Help" in screen_text(app).splitlines()[-1]


# UX-006: the list's Enter isn't offered under a dialog


async def test_dialogs_dont_show_the_lists_enter_key(tmp_path):
    make_epub(tmp_path / "Story.epub", ch1=CH1)
    app = LibraryApp(tmp_path)
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.pause()
        assert "Clean" in screen_text(app).splitlines()[-1]
        await pilot.press("s")
        await pilot.pause()
        assert "Clean" not in screen_text(app).splitlines()[-1]  # Enter saves the dialog, it doesn't clean


# UX-005: checkbox state is not colour only


async def test_an_unticked_checkbox_draws_no_x():
    from textual.app import App

    class Boxes(App):
        def compose(self):
            yield Checkbox("on", True, id="on")
            yield Checkbox("off", False, id="off")

    app = Boxes()
    async with app.run_test() as pilot:
        await pilot.pause()
        text = screen_text(app)
        assert "X\u258c on" in text and "X\u258c off" not in text
        app.query_one("#off", Checkbox).value = True
        await pilot.pause()
        assert "X\u258c off" in screen_text(app)


# UX-004: messages can be read again after their toast is gone


async def test_l_shows_every_message_again(tmp_path):
    app = LibraryApp(tmp_path)
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.pause()
        app.notify("Not saved: Story changed on disk meanwhile.", severity="error")
        app.clear_notifications()
        await pilot.press("l")
        await pilot.pause()
        assert isinstance(app.screen, ReportScreen)
        assert "Error: Not saved: Story changed on disk meanwhile." in "\n".join(app.screen.lines)


# UX-002: one mode per run; "change nothing" is never overridden


@pytest.mark.parametrize(
    "argv",
    [
        ["clean", "BOOK", "--auto", "--report-only"],
        ["BOOK", "--set", "title=X"],
        ["split", "BOOK", "every 2", "--chapters"],
        ["report", "BOOK", "--auto"],
        ["meta", "BOOK", "--split", "every 2"],
        ["BOOK", "--fonts", "x.ttf"],
        ["BOOK", "--dir", "."],
    ],
)
def test_mixed_commands_are_refused_and_write_nothing(tmp_path, capsys, argv):
    book = make_epub(tmp_path / "Story.epub", ch1=CH1)
    with pytest.raises(SystemExit) as stop:  # one command per run: options of another are usage errors
        cli.main([str(book) if arg == "BOOK" else arg for arg in argv])
    assert stop.value.code == 2
    assert sorted(p.name for p in tmp_path.iterdir()) == ["Story.epub"]
    assert capsys.readouterr().err.strip()


def test_meta_with_set_writes_without_the_form(tmp_path):
    book = make_meta_epub(tmp_path / "Story.epub")
    assert cli.main(["meta", str(book), "--set", "title=New"]) == 0
    assert (tmp_path / "Story.fixed.epub").exists()


# UX-003: the report alone goes to stdout


def test_report_stdout_holds_only_the_report(tmp_path, capsys):
    book = make_epub(tmp_path / "Story.epub", ch1=CH1)
    assert cli.main(["report", str(book), "--no-spelling"]) == 0
    first = capsys.readouterr()
    assert cli.main(["report", str(book), "--no-spelling"]) == 0  # from the saved scan this time
    second = capsys.readouterr()
    assert first.out == second.out and first.out.splitlines()[0].endswith(")")  # the stats line, no bars
    assert "Used the saved scan" in second.err and "Checking" in first.err


# DES-003: ops are checked, and an op without a handler never deletes anything


def test_an_unknown_op_is_a_checker_error_not_a_finding(tmp_path, monkeypatch):
    from sift.checkers.base import Checker

    class Typo(Checker):
        id = "typo_op"

        def check(self, para):
            yield Finding(0, 1, None, "x", op="remove_blok")

    monkeypatch.setattr("sift.clean.scan.all_checkers", lambda: [Typo])
    book = EpubBook(make_epub(tmp_path / "Story.epub", ch1=CH1))
    book.load("en")
    cfg = Config(spelling=False)
    assert scan(book, cfg) == []
    assert any("unknown op 'remove_blok'" in w for w in cfg.warnings)


def test_a_structural_op_without_a_handler_is_skipped(tmp_path, monkeypatch):
    import sift.clean.apply as apply_mod
    import sift.clean.issues as issues_mod
    from sift.checkers.base import Checker

    monkeypatch.setattr(issues_mod, "STRUCTURAL", issues_mod.STRUCTURAL | {"shred"})
    monkeypatch.setattr(apply_mod, "remove_block", lambda block: pytest.fail("deleted a block"))
    book = EpubBook(make_epub(tmp_path / "Story.epub", ch1=CH1))
    book.load("en")
    para = next(book.paragraphs())
    issue = Issue(0, Checker(), para, Finding(0, 1, None, "x", op="shred"), para.text[:1], True)
    applied, skipped = apply_fixes([issue], book)
    assert applied == [] and "no way to apply 'shred'" in skipped[0]


# DES-002: results carry their level, not prose to parse


def test_a_book_changed_meanwhile_is_an_error_report(tmp_path):
    src = make_epub(tmp_path / "Story.epub", ch1=CH1)
    s = session.scan_book(src, session.ScanOptions(no_spelling=True))
    s.stamp = (1, 1)  # read when it was different
    report = session.write_in_library(src, s, (set(), "epub", False))
    assert report.failed and report.level == "error"


def test_a_missing_change_log_makes_a_metadata_save_a_warning(tmp_path, monkeypatch):
    path = make_meta_epub(tmp_path / "Story.epub")
    book = EpubBook(path)
    monkeypatch.setattr(edits, "write_change_log", lambda p, data: "warning: could not save the change log")
    report = session.save_metadata_in_library(
        path, book, with_changes(read_metadata(book), {"title": "New"}), session.file_stamp(path)
    )
    assert report.level == "warning" and "could not save the change log" in report.text


# DES-004: settings come in as arguments, not from the file deep inside


def test_session_uses_the_defaults_it_is_given(tmp_path):
    src = make_meta_epub(tmp_path / "Story.epub")
    s = session.scan_book(src, session.ScanOptions(no_spelling=True))
    title = read_metadata(EpubBook(src)).title
    d = Defaults(rename_pattern="{title}", rename_after_clean=True)  # nothing saved on disk
    report = session.write_in_library(src, s, (set(), "epub", False), d)
    assert not report.failed and (tmp_path / f"{title}.epub").exists() and not src.exists()


def test_lower_layers_dont_read_settings_or_the_library_folder():
    """device/ gets settings as arguments; epub/ and common/ never depend on files/ (DES-004, DES-006)."""
    bad = [
        f"{f.relative_to(SRC)}"
        for layer, banned in (("device", "sift.files.settings"), ("epub", "sift.files"), ("common", "sift.files"))
        for f in (SRC / layer).rglob("*.py")
        if banned in f.read_text("utf-8")
    ]
    assert bad == []


# DES-007: a settings save that fails says so


def test_a_read_only_config_folder_is_reported(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "save_settings", lambda data: "Could not save settings: read-only")
    folder, problem = set_library(tmp_path)
    assert folder == tmp_path.resolve() and "read-only" in problem


# DES-008: rule 4, no em dash characters anywhere


def test_no_em_dash_characters_in_code_or_docs():
    files = [*SRC.rglob("*.py"), *SRC.rglob("*.tcss"), *(ROOT / "tests").rglob("*.py")]
    files += [ROOT / "README.md", *[p for p in [ROOT / "CLAUDE.md"] if p.exists()]]  # the Nix build has no CLAUDE.md
    found = [
        f"{f.relative_to(ROOT)}:{n}"
        for f in files
        for n, line in enumerate(f.read_text("utf-8").splitlines(), 1)
        if "\u2014" in line
    ]
    assert found == []
