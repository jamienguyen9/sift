"""--update: clean a newer download the way the last copy was cleaned, reviewing only new text."""

from __future__ import annotations

import json
import os
import shutil

import pytest
from textual.widgets import Static

from samples import PNG, make_toc_epub
from sift import cli, session
from sift.common.errors import EpubError
from sift.epub.book import EpubBook
from sift.epub.metadata import BookMeta, read_metadata
from sift.session import ScanOptions
from sift.tui.app import FixerApp
from sift.tui.review import IssueTree
from sift.tui.screens import FormatScreen

OLD = [
    "<h1>Chapter 1</h1><p>He waited... and waited.</p><p>She sighed... then left.</p>",
    "<h1>Chapter 2</h1><p>The wind... howled.</p><p>Rain fell on the hill.</p>",
]
NEW = OLD + ["<h1>Chapter 3</h1><p>Dawn came... at last.</p><p>She sighed... then left.</p>"]
OPTS = ScanOptions(no_spelling=True)


def first_clean(tmp_path, cover=None):
    """Clean the first download: one ellipsis left as it was (unticked), one typed by hand, a title set."""
    s = session.scan_book(make_toc_epub(tmp_path / "old.epub", OLD), OPTS)
    dots = {i.para.text: i for i in s.issues if i.checker.id == "ellipsis"}
    keep, typed = dots["She sighed... then left."], dots["The wind... howled."]
    typed.custom = " -"
    s.meta_edit = read_metadata(s.book)
    s.meta_edit.title = "The Wind Book"
    s.meta_edit.new_cover = cover
    out = tmp_path / "old.fixed.epub"
    chosen = {i.id for i in s.issues if i.default and i.fixable} - {keep.id}
    outcome = session.apply_and_write(s, (chosen, "epub", False), out)
    assert session.write_log(session.log_path(out), outcome) is None
    return out


def texts(path):
    book = EpubBook(path)
    book.load("en")
    return [p.text for p in book.paragraphs() if not p.text.startswith("Chapter")]


def test_a_newer_download_repeats_every_choice_and_reviews_only_new_text(tmp_path):
    out = first_clean(tmp_path)
    s = session.scan_book(make_toc_epub(tmp_path / "new.epub", NEW), ScanOptions(no_spelling=True, update=str(out)))
    review = [i for gs in s.sections.values() for g in gs for i in g.issues]
    assert {i.para.text for i in review} == {"Dawn came... at last."}  # a sentence seen before is decided
    assert "Repeated" in s.notes[-1].text and "1 finding in new or changed text" in s.notes[-1].text
    chosen = {i.id for i in review if i.default and i.fixable}
    outcome = session.apply_and_write(s, (s.replayed | chosen, "epub", False), tmp_path / "new.fixed.epub")
    got = texts(tmp_path / "new.fixed.epub")
    assert got[:2] == ["He waited… and waited.", "She sighed... then left."]  # ticked; left as it was
    assert "The wind - howled." in got  # typed by hand last time, typed again
    assert got[-2:] == ["Dawn came… at last.", "She sighed... then left."]  # new text: the default fix
    assert read_metadata(EpubBook(tmp_path / "new.fixed.epub")).title == "The Wind Book"
    assert outcome.seen  # the next download can be compared with this one


def test_update_from_the_command_line(tmp_path, capsys):
    out = first_clean(tmp_path)
    new = make_toc_epub(tmp_path / "new.epub", NEW)
    assert cli.main([str(new), "--auto", "--no-spelling", "--update", str(out)]) == 0
    assert "Repeated" in capsys.readouterr().err
    assert "She sighed... then left." in texts(tmp_path / "new.fixed.epub")
    log = json.loads((tmp_path / "changes" / "new.fixed.epub.changes.json").read_text("utf-8"))
    assert log["seen"] and all(e["para"] for e in log["applied"])

    other = make_toc_epub(tmp_path / "other.epub", ["<p>Nothing alike here... at all.</p>"])
    assert cli.main([str(other), "--auto", "--no-spelling", "--update", str(out)]) == 1
    assert "shares no text" in capsys.readouterr().err
    assert not (tmp_path / "other.fixed.epub").exists()
    assert cli.main([str(new), str(other), "--auto", "--update", str(out)]) == 2  # one book at a time
    assert cli.main([str(new), "--update", str(tmp_path / "missing.epub")]) == 2
    assert cli.main([str(new), "--auto", "--update", str(other)]) == 1  # never cleaned: no log
    assert "No change log found" in capsys.readouterr().err


def test_a_library_log_from_before_hashes_is_read_with_its_original(tmp_path):
    """Library mode: the cleaned book in the folder, the original and its log in old/."""
    out = first_clean(tmp_path)
    lib = tmp_path / "lib"
    (lib / "old").mkdir(parents=True)
    shutil.copy(out, lib / "Book.epub")
    shutil.copy(tmp_path / "old.epub", lib / "old" / "Book.epub")
    log = json.loads(session.log_path(out).read_text("utf-8"))
    del log["seen"]
    for e in log["applied"]:
        del e["para"]
    (lib / "old" / "Book.epub.changes.json").write_text(json.dumps(log), "utf-8")
    assert session.find_log(lib / "Book.epub") == lib / "old" / "Book.epub.changes.json"
    s = session.scan_book(
        make_toc_epub(tmp_path / "new.epub", NEW), ScanOptions(no_spelling=True, update=str(lib / "Book.epub"))
    )
    assert [i.para.text for gs in s.sections.values() for g in gs for i in g.issues] == ["Dawn came... at last."]
    typed = next(i for i in s.issues if i.para.text == "The wind... howled." and i.checker.id == "ellipsis")
    assert typed.id in s.replayed and typed.custom == " -"

    (lib / "old" / "Book.epub").unlink()  # an old log alone can't say which paragraphs were seen
    with pytest.raises(EpubError, match="older Sift"):
        session.scan_book(tmp_path / "new.epub", ScanOptions(no_spelling=True, update=str(lib / "Book.epub")))


def test_metadata_is_only_carried_from_a_book(tmp_path):
    out = first_clean(tmp_path)
    log = session.log_path(out)
    s = session.scan_book(make_toc_epub(tmp_path / "new.epub", NEW), ScanOptions(no_spelling=True, update=str(log)))
    assert s.meta_edit is None and s.replayed  # a bare log has decisions but no title to keep
    assert isinstance(read_metadata(EpubBook(out)), BookMeta)


def test_findings_the_last_clean_never_offered_come_up_for_review(tmp_path):
    s = session.scan_book(make_toc_epub(tmp_path / "old.epub", OLD), OPTS)
    s.issues = [i for i in s.issues if i.para.text != "He waited... and waited."]  # as if a check was added since
    out = tmp_path / "old.fixed.epub"
    outcome = session.apply_and_write(s, ({i.id for i in s.issues if i.default and i.fixable}, "epub", False), out)
    session.write_log(session.log_path(out), outcome)
    s = session.scan_book(make_toc_epub(tmp_path / "new.epub", NEW), ScanOptions(no_spelling=True, update=str(out)))
    review = {i.para.text for gs in s.sections.values() for g in gs for i in g.issues}
    assert review == {"He waited... and waited.", "Dawn came... at last."}


def test_skip_also_leaves_out_fixes_repeated_from_the_last_clean(tmp_path):
    out = first_clean(tmp_path)
    new = make_toc_epub(tmp_path / "new.epub", NEW)
    assert cli.main([str(new), "--auto", "--no-spelling", "--update", str(out), "--skip", "ellipsis"]) == 0
    got = texts(tmp_path / "new.fixed.epub")
    assert "He waited... and waited." in got and "The wind... howled." in got  # picked last time, skipped now


def test_a_later_metadata_edit_does_not_hide_the_clean_log(tmp_path):
    """Library mode: clean, then change the title. The newest log in old/ has no decisions."""
    out = first_clean(tmp_path)
    lib = tmp_path / "lib"
    (lib / "old").mkdir(parents=True)
    shutil.copy(out, lib / "Book.epub")
    clean_log = lib / "old" / "Book.epub.changes.json"
    shutil.copy(session.log_path(out), clean_log)
    meta_log = lib / "old" / "Book (2).epub.changes.json"
    meta_log.write_text(json.dumps({"metadata": ["title: A -> B"]}), "utf-8")
    os.utime(clean_log, (1, 1))  # older than the metadata log
    assert session.find_log(lib / "Book.epub") == clean_log
    meta_log.write_text("{not json", "utf-8")  # a damaged log is passed over too
    assert session.find_log(lib / "Book.epub") == clean_log


def cover_of(path):
    book = EpubBook(path)
    return book.data[read_metadata(book).cover]


def test_a_cover_you_chose_is_kept_and_a_matching_one_left_alone(tmp_path):
    (tmp_path / "art.png").write_bytes(PNG)
    out = first_clean(tmp_path, cover=tmp_path / "art.png")
    new = session.scan_book(make_toc_epub(tmp_path / "new.epub", NEW), ScanOptions(no_spelling=True, update=str(out)))
    outcome = session.apply_and_write(new, (set(), "epub", False), tmp_path / "new.fixed.epub")
    assert cover_of(tmp_path / "new.fixed.epub") == PNG
    assert any(c.startswith("cover:") for c in outcome.meta_changes)

    again = session.scan_book(tmp_path / "new.fixed.epub", ScanOptions(no_spelling=True, update=str(out)))
    outcome = session.apply_and_write(again, (set(), "epub", False), tmp_path / "again.epub")
    assert cover_of(tmp_path / "again.epub") == PNG and not outcome.meta_changes  # same cover: nothing to do


def test_only_what_is_chosen_is_applied(tmp_path):
    out = first_clean(tmp_path)
    s = update_scan(tmp_path, out, NEW)
    session.apply_and_write(s, (set(), "epub", False), tmp_path / "new.fixed.epub")
    assert texts(tmp_path / "new.fixed.epub") == texts(tmp_path / "new.epub")


def update_scan(tmp_path, previous, bodies):
    new = make_toc_epub(tmp_path / "new.epub", bodies)
    return session.scan_book(new, ScanOptions(no_spelling=True, update=str(previous)))


async def apply_as_epub(pilot, app):
    await pilot.press("ctrl+a")
    await pilot.pause()
    assert isinstance(app.screen, FormatScreen)
    await pilot.click("#epub")
    await pilot.pause()


async def test_the_review_shows_repeated_fixes_and_its_total_is_what_gets_applied(tmp_path):
    s = update_scan(tmp_path, first_clean(tmp_path), NEW)
    app = FixerApp(scanned=s)
    async with app.run_test(size=(120, 36)) as pilot:
        await pilot.pause()
        repeated, new = app.screen.query_one(IssueTree).root.children
        assert "Repeated from your last clean" in str(repeated.label) and not repeated.is_expanded
        assert "New since your last clean" in str(new.label) and new.is_expanded
        assert s.replayed and app.selected == s.ticked_ids() and s.replayed <= app.selected
        total = str(app.screen.query_one("#total", Static).render())
        assert f"{len(app.selected)} fixes ({len(s.replayed)} repeated)" in total
        await apply_as_epub(pilot, app)
    choice = app.return_value[1].choice
    assert len(session.apply_and_write(s, choice, tmp_path / "new.fixed.epub").applied) == len(choice[0])


async def test_a_repeated_fix_can_be_unticked(tmp_path):
    s = update_scan(tmp_path, first_clean(tmp_path), NEW)
    app = FixerApp(scanned=s)
    async with app.run_test(size=(120, 36)) as pilot:
        await pilot.pause()
        await pilot.press("x")  # the cursor starts on the repeated section
        assert not s.replayed & app.selected and app.selected  # the new fix stays ticked
        await apply_as_epub(pilot, app)
    session.apply_and_write(s, app.return_value[1].choice, tmp_path / "new.fixed.epub")
    got = texts(tmp_path / "new.fixed.epub")
    assert got[0] == "He waited... and waited." and got[-2] == "Dawn came… at last."


async def test_decisions_from_a_bare_log_can_be_saved(tmp_path):
    out = first_clean(tmp_path)
    s = update_scan(tmp_path, session.log_path(out), OLD)  # nothing new, and no title to carry over
    app = FixerApp(scanned=s)
    async with app.run_test(size=(120, 36)) as pilot:
        await pilot.pause()
        last = app.screen.query_one(IssueTree).root.children[-1]
        assert "Nothing new since your last clean" in str(last.label)
        await apply_as_epub(pilot, app)
    assert app.return_value[1].choice[0] == s.replayed


async def test_ignoring_a_word_reaches_its_repeated_and_new_places(tmp_path):
    old = ["<h1>Chapter 1</h1><p>I will recieve it soon enough.</p>"]
    new = old + ["<h1>Chapter 2</h1><p>You may recieve another one too.</p>"]
    s = session.scan_book(make_toc_epub(tmp_path / "old.epub", old), ScanOptions())
    out = tmp_path / "old.fixed.epub"
    chosen = s.ticked_ids() | {i.id for i in s.issues if i.original == "recieve"}
    session.write_log(session.log_path(out), session.apply_and_write(s, (chosen, "epub", False), out))
    s = session.scan_book(make_toc_epub(tmp_path / "new.epub", new), ScanOptions(update=str(out)))
    words = {i.id for i in s.issues if i.original == "recieve"}
    assert words & s.replayed and words - s.replayed
    app = FixerApp(scanned=s)
    async with app.run_test(size=(120, 36)) as pilot:
        await pilot.pause()
        tree = app.screen.query_one(IssueTree)
        repeated = tree.root.children[0]
        repeated.expand_all()
        await pilot.pause()
        group = next(n for n in repeated.children if n.data.kind == "group" and n.data.group.key == "recieve")
        tree.move_cursor(group)
        await pilot.press("i")
        assert not words & app.selected
