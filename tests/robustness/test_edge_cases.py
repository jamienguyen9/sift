"""Edge cases a user can hit: odd names, stopping jobs, quitting mid-save."""

from __future__ import annotations

import threading

from samples import CH1, HEAD, TAIL, make_epub, make_meta_epub
from sift import session
from sift.epub.book import EpubBook
from sift.epub.metadata import apply_metadata, read_metadata, with_changes
from sift.epub.writer import write_epub
from sift.files import library
from sift.session import BatchRequest, ScanOptions, run_batch, scanning, writing
from sift.tui.library import BookTable, LibraryApp
from sift.tui.progress import WorkScreen
from sift.tui.review import ReviewScreen
from timing import assert_no_slower, timed
from uihelp import messages, settle, until

ODD = "[Translated] Title [/bold]"  # a closing tag with no opening one used to crash the list


def odd_library(tmp_path):
    lib = tmp_path / "Books"
    lib.mkdir()
    book = EpubBook(make_meta_epub(tmp_path / "src.epub"))
    apply_metadata(book, with_changes(read_metadata(book), {"title": ODD, "authors": "[red]Ann"}))
    write_epub(book, lib / "Odd [x] [@click=app.quit].epub")
    return lib


async def test_brackets_in_titles_and_file_names_are_plain_text(tmp_path):
    app = LibraryApp(odd_library(tmp_path))
    async with app.run_test(size=(120, 36)) as pilot:
        await pilot.pause()
        row = app.query_one(BookTable).get_row_at(0)
        assert (str(row[1]), str(row[2])) == (ODD, "[red]Ann")
        await pilot.press("enter")
        await settle(pilot)
        assert isinstance(app.screen, ReviewScreen)
        context = app.screen.query_one("#app-context").render()
        assert str(context) == "Odd [x] [@click=app.quit] · EPUB"
        app.notify("[/oops] stays as text")  # notifications never read markup
        await pilot.pause()
        assert app.is_running


def hold(monkeypatch, module, name) -> tuple[threading.Event, threading.Event]:
    """Make module.name wait until the test releases it, so the test's keys always land mid-job.
    Returns (started, release). The wait is capped, so a forgotten release can't hang the suite."""
    real, started, release = getattr(module, name), threading.Event(), threading.Event()

    def wait_then_run(*args, **kwargs):
        started.set()
        release.wait(30)
        return real(*args, **kwargs)

    monkeypatch.setattr(module, name, wait_then_run)
    return started, release


async def test_esc_stops_opening_a_book(tmp_path, monkeypatch):
    lib = tmp_path / "Books"
    lib.mkdir()
    original = make_epub(lib / "Story.epub", ch1=CH1).read_bytes()
    started, release = hold(monkeypatch, scanning, "scan")
    app = LibraryApp(lib)
    async with app.run_test(size=(120, 36)) as pilot:
        await pilot.pause()
        await pilot.press("enter")
        await until(pilot, started.is_set)
        assert isinstance(app.screen, WorkScreen)
        await pilot.press("escape")
        release.set()
        await settle(pilot)
        assert app.screen is app.screen_stack[0]
        assert any("Stopped opening Story" in m for m in messages(app))
    assert (lib / "Story.epub").read_bytes() == original and not (lib / "old").exists()


async def test_quit_waits_for_a_save(tmp_path, monkeypatch):
    lib = tmp_path / "Books"
    lib.mkdir()
    make_epub(lib / "Story.epub", ch1=CH1)
    started, release = hold(monkeypatch, library, "swap_in")
    app = LibraryApp(lib)
    async with app.run_test(size=(120, 36)) as pilot:
        await pilot.pause()
        await pilot.press("enter")
        await settle(pilot)
        await pilot.press("ctrl+a")
        await pilot.pause()
        await pilot.click("#epub")
        await until(pilot, started.is_set)
        assert isinstance(app.screen, WorkScreen)
        await pilot.press("ctrl+q", "escape")  # neither may cut the save short
        await pilot.pause()
        assert app.is_running and isinstance(app.screen, WorkScreen)
        assert any("Sift can quit once this job is done" in m for m in messages(app))
        release.set()
        await settle(pilot)
        assert app.screen is app.screen_stack[0]
    assert (lib / "old" / "Story.epub").exists() and (lib / "Story.epub").exists()


async def test_quit_while_opening_stops_the_scan_then_quits(tmp_path, monkeypatch):
    lib = tmp_path / "Books"
    lib.mkdir()
    make_epub(lib / "Story.epub", ch1=CH1)
    started, release = hold(monkeypatch, scanning, "scan")
    app = LibraryApp(lib)
    async with app.run_test(size=(120, 36)) as pilot:
        await pilot.pause()
        await pilot.press("enter")
        await until(pilot, started.is_set)
        await pilot.press("ctrl+q")
        release.set()
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert not app.is_running


def test_a_stopped_batch_leaves_the_rest_untouched(tmp_path):
    books = [make_epub(tmp_path / f"B{k}.epub", ch1=CH1) for k in range(3)]
    before = [b.read_bytes() for b in books]
    calls = []

    def progress(stage, done, total):
        calls.append(stage)
        if stage.startswith("Book 2 of 3") and stage.endswith("Writing"):
            raise session.Cancelled

    req = BatchRequest(books, "epub", False, False, False)
    message, lines = run_batch(req, ScanOptions(), progress)
    assert "1 cleaned" in message and "2 stopped" in message
    assert lines[-1] == "Stopped: 2 books left untouched."
    assert books[0].read_bytes() != before[0]  # finished before the stop: kept
    assert [b.read_bytes() for b in books[1:]] == before[1:]


def test_batch_with_both_formats_of_one_book(tmp_path):
    lib = tmp_path / "Books"
    lib.mkdir()
    epub = make_epub(lib / "Story.epub", ch1=CH1)
    kepub = make_epub(lib / "Story.kepub.epub", ch1=CH1)
    req = BatchRequest([epub, kepub], "kepub", False, False, False)
    message, lines = run_batch(req, ScanOptions())
    assert "1 cleaned, 1 unchanged" in message and "make way for an earlier book" in lines[-1]
    assert sorted(p.name for p in (lib / "old").iterdir() if p.suffix == ".epub") == ["Story.epub", "Story.kepub.epub"]
    assert not (lib / "old" / "Story.kepub (2).epub").exists()  # the fresh copy was not cleaned again


async def test_quit_asks_after_a_typed_fix(scanned):
    from sift.detect.scan import group_issues
    from sift.tui.app import FixerApp
    from sift.tui.screens import ConfirmScreen, EditScreen

    book, _, issues = scanned
    app = FixerApp(book, group_issues(issues))
    async with app.run_test(size=(140, 45)) as pilot:
        await pilot.pause()
        screen = app.screen
        tree = screen.query_one("IssueTree")
        group = next(
            n
            for s in tree.root.children
            for n in s.children
            if n.data.kind == "group"
            and n.data.group.issues[0].f.op == "replace"
            and all(i in screen.selected for i in screen.ids(n.data))
        )
        tree.move_cursor(group)
        await pilot.pause()
        await pilot.press("e")
        await pilot.pause()
        assert isinstance(app.screen, EditScreen)
        await pilot.press("enter")  # keep the suggested text: picks unchanged, but a fix was typed
        await pilot.pause()
        await pilot.press("q")
        await pilot.pause()
        assert isinstance(app.screen, ConfirmScreen)


def test_stray_ampersands_and_unknown_entities_still_load(tmp_path):
    from sift.epub.xmlutil import numeric_entities

    assert numeric_entities(b"<p>Tom & Jerry, AT&T &bogus; &nbsp; &amp;</p>") == (
        b"<p>Tom &amp; Jerry, AT&amp;T &amp;bogus; &#160; &amp;</p>"
    )
    literal = b"<s><![CDATA[a && b &nbsp;]]></s><!-- x & y -->"
    assert numeric_entities(literal) == literal  # valid XML stays exactly as it was
    path = make_epub(tmp_path / "amp.epub", ch1=HEAD + "<p>Tom & Jerry  went home.</p>" + TAIL)
    book = EpubBook(path)
    book.load("en")
    assert any("Tom & Jerry" in p.text for d in book.docs for p in d.paragraphs)


def test_windows_backslashes_in_zip_names(tmp_path):
    import zipfile

    from samples import CONTAINER, OPF

    path = tmp_path / "win.epub"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("mimetype", "application/epub+zip")
        zf.writestr("META-INF\\container.xml", CONTAINER)
        zf.writestr("OEBPS\\content.opf", OPF)
        zf.writestr("OEBPS\\Text\\ch1.xhtml", CH1)
        zf.writestr("OEBPS\\Text\\ch2.xhtml", CH1)
    book = EpubBook(path)
    book.load("en")
    out = tmp_path / "out.epub"
    write_epub(book, out)
    with zipfile.ZipFile(out) as zf:
        assert "OEBPS/Text/ch1.xhtml" in zf.namelist()


def test_many_fixes_in_one_huge_paragraph(tmp_path):
    from sift.clean.apply import apply_fixes
    from sift.common.config import Config
    from sift.detect.scan import scan

    def repeats(name, body):
        book = EpubBook(make_epub(tmp_path / name, ch1=HEAD + body + TAIL))
        book.load("en")
        return book, [i for i in scan(book, Config(lang="en", spelling=False)) if i.checker.id == "repeat"]

    split_book, split_issues = repeats("split.epub", ("<p>" + "a the the b, " * 10 + "</p>") * 2000)
    book, issues = repeats("big.epub", "<p>" + "a the the b, " * 20000 + "</p>")
    usual, _ = timed(lambda: apply_fixes(split_issues, split_book))
    odd, (applied, skipped) = timed(lambda: apply_fixes(issues, book))
    assert len(applied) == 20000 and not skipped
    assert_no_slower(odd, usual)  # was quadratic: about a minute
    block = next(p.block for d in book.docs for p in d.paragraphs if p.text.startswith("a "))
    assert "the the" not in "".join(block.itertext()) and "a the b" in "".join(block.itertext())


async def test_second_ctrl_q_leaves_a_stuck_scan(tmp_path, monkeypatch):
    lib = tmp_path / "Books"
    lib.mkdir()
    make_epub(lib / "Story.epub", ch1=CH1)
    started, release = hold(monkeypatch, scanning, "scan")  # stands in for a rule that never finishes
    app = LibraryApp(lib)
    try:
        async with app.run_test(size=(120, 36)) as pilot:
            await pilot.pause()
            await pilot.press("enter")
            await until(pilot, started.is_set)
            await pilot.press("ctrl+q")
            await pilot.pause()
            assert app.is_running and any("Ctrl+Q again" in m for m in messages(app))
            await pilot.press("ctrl+q")
            await pilot.pause()
            assert not app.is_running and app.abandoned  # cli.leave_if_abandoned then ends the process
    finally:
        release.set()  # let the stuck thread end with the test


def test_control_characters_in_a_typed_fix_are_dropped(scanned, tmp_path):
    from sift.clean.apply import apply_fixes

    book, _, issues = scanned
    fix = next(i for i in issues if i.f.op == "replace" and i.fixable)
    fix.custom = "ok\x01\x0b"
    applied, _ = apply_fixes([fix], book)
    assert applied == [fix]
    write_epub(book, tmp_path / "out.epub")  # used to raise ValueError from lxml


def test_one_odd_book_does_not_stop_a_batch(tmp_path, monkeypatch):
    books = [make_epub(tmp_path / f"B{k}.epub", ch1=CH1) for k in range(3)]
    real = session.apply_and_write

    def odd(s, choice, out):
        if s.book.path.name == "B1.epub":
            raise ValueError("something unexpected")
        return real(s, choice, out)

    monkeypatch.setattr(writing, "apply_and_write", odd)
    message, lines = run_batch(BatchRequest(books, "epub", False, False, False), ScanOptions())
    assert "2 cleaned, 1 failed" in message and any("unexpected error" in line for line in lines)


async def test_a_book_changed_during_review_is_not_overwritten(tmp_path):
    from sift.tui.review import ReviewScreen

    lib = tmp_path / "Books"
    lib.mkdir()
    book = make_epub(lib / "Story.epub", ch1=CH1)
    app = LibraryApp(lib)
    async with app.run_test(size=(120, 36)) as pilot:
        await pilot.pause()
        await pilot.press("enter")
        await settle(pilot)
        assert isinstance(app.screen, ReviewScreen)
        newer = make_epub(tmp_path / "newer.epub", ch1=CH1.replace("Hermione", "Luna")).read_bytes()
        book.write_bytes(newer)  # e.g. calibre updated it meanwhile
        await pilot.press("ctrl+a")
        await pilot.pause()
        await pilot.click("#epub")
        await settle(pilot)
        assert any("changed on disk" in m for m in messages(app))
    assert book.read_bytes() == newer and not (lib / "old").exists()


async def test_review_says_when_only_page_structure_is_wrong(tmp_path):
    from textual.widgets import Static

    from sift.tui.review import ReviewScreen

    lib = tmp_path / "Books"
    lib.mkdir()
    make_epub(lib / "B.epub", ch1=HEAD + '<p align="center">Clean text here.</p>' + TAIL)
    app = LibraryApp(lib)
    async with app.run_test(size=(120, 36)) as pilot:
        await pilot.pause()
        await pilot.press("enter")
        await settle(pilot)
        assert isinstance(app.screen, ReviewScreen)
        assert "No text problems found" in str(app.screen.query_one("#preview", Static).render())
        await pilot.press("x", "e", "i")  # nothing to act on: no crash
        await pilot.pause()
        assert isinstance(app.screen, ReviewScreen)


async def test_metadata_save_refuses_a_book_changed_meanwhile(tmp_path):
    from sift.epub.metadata import read_metadata, with_changes

    lib = tmp_path / "Books"
    lib.mkdir()
    path = make_meta_epub(lib / "M.epub")
    app = LibraryApp(lib)
    async with app.run_test(size=(120, 36)) as pilot:
        await pilot.pause()
        book = EpubBook(path)
        stamp = session.file_stamp(path)
        path.write_bytes(path.read_bytes() + b"")  # same bytes, but touched: a newer copy
        import os

        os.utime(path, ns=(stamp[1] + 10**9, stamp[1] + 10**9))
        app._save_metadata(path, book, with_changes(read_metadata(book), {"title": "New"}), stamp)
        await settle(pilot)  # saving runs as a background job
        assert any("changed on disk" in m for m in messages(app)) and not (lib / "old").exists()


def one_paragraph_chapter(tmp_path, sentence: str, times: int, per_paragraph: int = 0):
    """A book whose chapter is one <p> (scraped chapters joined with <br>, whole-book TXT conversions),
    or with per_paragraph, the same text in ordinary paragraphs to compare it with."""
    if per_paragraph:
        body = ("<p>" + sentence * per_paragraph + "</p>") * (times // per_paragraph)
    else:
        body = "<p>" + sentence * times + "</p>"
    book = EpubBook(make_epub(tmp_path / f"one{per_paragraph}.epub", ch1=HEAD + body + TAIL))
    book.load("en")
    return book


def test_spelling_in_one_huge_paragraph(tmp_path):
    from sift.checkers.spelling import Spelling
    from sift.clean.spell import SpellBackend
    from sift.common.config import Config

    sentence = "Zorbax walked into the room and looked at the old table. "
    book = one_paragraph_chapter(tmp_path, sentence, 5000)
    split = one_paragraph_chapter(tmp_path, sentence, 5000, per_paragraph=5)
    cfg = Config(lang="en")
    cfg.spell = SpellBackend.create(cfg)
    usual, _ = timed(lambda: Spelling().prepare(split, cfg))
    odd, _ = timed(lambda: Spelling().prepare(book, cfg))
    assert_no_slower(odd, usual)  # was quadratic: 10 s here, minutes for a whole book in one <p>


def test_rule_matching_all_through_one_huge_paragraph(tmp_path):
    from sift.clean.rules import Rule
    from sift.common.config import Config
    from sift.detect.scan import scan

    sentence = "He walked into the quiet room and looked at the old table... "
    book = one_paragraph_chapter(tmp_path, sentence, 8000)
    split = one_paragraph_chapter(tmp_path, sentence, 8000, per_paragraph=5)
    cfg = Config(lang="en", spelling=False)
    cfg.rules = [Rule("room", "quiet room", "silent room")]
    usual, _ = timed(lambda: scan(split, cfg))
    odd, issues = timed(lambda: scan(book, cfg))
    assert_no_slower(odd, usual)  # every finding checked against every rule match: about 11 s
    assert sum(i.checker.id == "user_rule" for i in issues) == sum(i.checker.id == "ellipsis" for i in issues) == 8000


def test_zero_width_strips_among_many_removed_footers(tmp_path):
    from sift.checkers import all_checkers
    from sift.clean.apply import apply_fixes
    from sift.clean.issues import Finding, Issue, Op

    footer = "<p>Please visit example-novels.net to read the latest chapters for free.</p>"
    by_id = {c.id: c() for c in all_checkers()}

    def strips(n):
        body = "".join(f"<p>wo\u200brd {k}</p>" + (footer if k % 5 == 0 else "") for k in range(n))
        book = EpubBook(make_epub(tmp_path / f"zw{n}.epub", ch1=HEAD + body + TAIL))
        book.load("en")
        issues = []
        for p in book.paragraphs():
            footer_para = p.text.startswith("Please")
            if not footer_para and "\u200b" not in p.text:
                continue  # the chapter heading
            op, checker = (Op.REMOVE_BLOCK, "boilerplate") if footer_para else (Op.STRIP_INVISIBLE, "zero_width")
            issues.append(
                Issue(len(issues), by_id[checker], p, Finding(0, len(p.text), None, "g", op=op), p.text, True)
            )
        return book, issues

    small, small_issues = strips(5000)
    book, issues = strips(40000)
    eighth, _ = timed(lambda: apply_fixes(small_issues))
    odd, (applied, skipped) = timed(lambda: apply_fixes(issues))
    assert_no_slower(odd, 8 * eighth, times=3)  # list.remove per strip was quadratic: 64 times, about 13 s
    assert len(applied) == len(issues) == 48000 and not skipped
    text = "".join(next(d for d in book.docs if d.paragraphs).tree.getroot().itertext())
    assert "\u200b" not in text and "Please visit" not in text and "word 39999" in text
