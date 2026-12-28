"""Cases from the third round of real books (The Academy's Undercover Professor, The Author's POV),
each with a red herring."""

from __future__ import annotations

import re
import zipfile

from samples import TITLE_LINES, found, make_toc_epub
from sift.checkers.boilerplate import TranslatorNote
from sift.clean.apply import apply_fixes
from sift.clean.issues import Finding, Issue, Op
from sift.clean.spell import SpellBackend
from sift.common.config import Config
from sift.detect.scan import scan
from sift.epub.book import EpubBook
from sift.epub.writer import write_epub


def scan_book(path):
    book = EpubBook(path)
    book.load("en")
    cfg = Config(lang="en")
    cfg.spell = SpellBackend.create(cfg)
    return book, scan(book, cfg)


def ticked(issues):
    return [i for i in issues if i.default and i.fixable]


def test_bare_headings_take_the_title_line_and_the_contents_follow(tmp_path):
    book, issues = scan_book(make_toc_epub(tmp_path / "w.epub", TITLE_LINES))
    moved = {i.para.doc.href.split("/")[-1]: i.replacement for i in found(issues, "title_line")}
    assert moved == {
        "c0.xhtml": "Chapter 1: To the Capital of the Empire (1)",
        "c1.xhtml": "Chapter 2 – Side Story 1: The End (1)",  # already says 'Chapter 2': kept as it is
        "c5.xhtml": "Chapter 6 Esmeralda (2)",  # the ')' outside the bold still belongs to it
        "c6.xhtml": "Chapter 7: The Apostles (2)",  # a <br> at the end of the line
    }  # red herrings: a story line, a titled heading, another number, a line with an image (it would go too)
    assert all(i.default for i in found(issues, "title_line"))
    apply_fixes(ticked(issues), book)
    write_epub(book, tmp_path / "out.epub")
    with zipfile.ZipFile(tmp_path / "out.epub") as z:
        ncx = z.read("OEBPS/toc.ncx").decode()
        c0, c2 = z.read("OEBPS/Text/c0.xhtml").decode(), z.read("OEBPS/Text/c2.xhtml").decode()
    assert "<text>Chapter 1: To the Capital of the Empire (1)</text>" in ncx  # the Kobo's contents
    assert "<text>Chapter 3</text>" in ncx and "<text>Chapter 5</text>" in ncx
    assert "<h1>Chapter 1: To the Capital of the Empire (1)</h1>" in c0 and "C1:" not in c0
    assert "Most parents dream." in c0 and "3: the count was wrong" in c2
    again, left = scan_book(tmp_path / "out.epub")
    assert not [(i.checker.id, i.f.group) for i in ticked(left)]


def test_title_line_stays_when_the_heading_fix_does_not_apply(tmp_path):
    book, issues = scan_book(make_toc_epub(tmp_path / "w.epub", TITLE_LINES[:1]))
    retitle = found(issues, "title_line")[0]
    retitle.para.block.text = "Chapter 1 (edited meanwhile)"  # the live text no longer matches the scan
    applied, skipped = apply_fixes([retitle], book)
    assert not applied and skipped
    doc = retitle.para.doc
    assert "To the Capital" in "".join(doc.tree.getroot().itertext())  # the title is never lost


def test_a_name_spelled_two_ways_is_listed_unticked(tmp_path):
    story = "<p>Rudger looked at Aidan, and then Rudger sighed.</p>" * 25 + "<p>“Hmm.” Clank! “Hmm…”</p>" * 25
    odd = (
        "<p>The nobles pointed at Ludger.</p><p>“Hmmm.” Clanck!</p>"  # a slip; two sounds
        "<p>Leo met Leon at the gate, and Leo smiled.</p>"  # two people a letter apart, in one paragraph
        "<p>Aiden waved.</p>"
    )
    leos = "<p>Then Leo left with Aidan.</p>" * 25
    book, issues = scan_book(make_toc_epub(tmp_path / "n.epub", [story, odd + leos]))
    got = {(i.original, i.replacement) for i in found(issues, "name_variant")}
    assert got == {("Ludger", "Rudger"), ("Aiden", "Aidan")}
    assert not any(i.default for i in found(issues, "name_variant"))
    assert "Ludger" not in {i.original for i in found(issues, "spelling")}  # listed once, as a name
    assert "“Ludger” 1× or “Rudger” 50×" in found(issues, "name_variant", "Ludger")[0].f.group


def test_one_letter_apart_ignores_a_letter_at_either_end():
    from sift.checkers.spelling import names_by_gap, one_letter_apart

    names = {"Rudger": 1, "Hans": 1, "Leo": 1, "Anna": 1, "Rotheron": 1}
    gaps = names_by_gap(names)
    near = {w: one_letter_apart(w, names, gaps) for w in ["Ludger", "Hanis", "Rotteron", "Rudgre", "Leon", "Ann"]}
    assert near == {
        "Ludger": {"Rudger"},
        "Hanis": {"Hans"},
        "Rotteron": {"Rotheron"},
        "Rudgre": {"Rudger"},
        "Leon": set(),  # 'Leo' and 'Leon' are usually two people
        "Ann": set(),
    }


def test_words_the_website_dropped_are_noted_not_fixed(tmp_path):
    lost = (
        "<p>The , , , and  that I mentioned a while ago are the basics.</p>"
        "<p>It was one of the  that make up the Source Code.</p>"
        "<p>She logged off the .</p>"
    )
    fine = (
        "<p>“Red, green, and blue,” he said. The end. It was the 1st day.</p>"
        "<p>He paused.  Then he left, as was his way.</p>"  # two spaces after a full stop
        "<p>Which one was the ... no, never mind. I'll take the, uh, red one.</p>"
    )
    book, issues = scan_book(make_toc_epub(tmp_path / "l.epub", [lost, fine]))
    notes = found(issues, "lost_text")
    assert sorted(i.para.index for i in notes) == [0, 1, 2]  # one note per gap, none in the second chapter
    assert all(not i.default and not i.fixable for i in notes)


def test_typewriter_spacing_turns_off_the_double_space_clue(tmp_path):
    spaced = "<p>He walked to the  door and opened  it.</p>" * 30
    book, issues = scan_book(make_toc_epub(tmp_path / "t.epub", [spaced + "<p>She logged off the .</p>"]))
    assert [i.f.message.split(":")[0] for i in found(issues, "lost_text")] == ["nothing after “the”"]


NOTES = [
    "<h1>Chapter 1</h1><p>He called her Oppa (T/N: Oppa means older brother) and she smiled.</p>"
    "<p>It was a chaebol [TL Note: a family-run group (like a zaibatsu)].</p>"
    "<p>He summoned a spirit.</p><p>TLN: spirit summoning and familiar summoning are different subjects.</p>"
    # red herrings: the story's own notes and an author's note
    "<p>(Note: the door was locked.) She left a note: back soon.</p><p>(A/N: thanks for reading!)</p>"
    "<p>TN-42 raised its arm and began.</p><p>The robot (TN-7) froze again.</p>"
]


def test_translator_notes_become_footnotes(tmp_path):
    book, issues = scan_book(make_toc_epub(tmp_path / "n.epub", NOTES))
    moved = found(issues, "translator_note", key=TranslatorNote.MOVE)
    assert len(moved) == 3 and all(i.default for i in moved)
    assert not any(i.default for i in found(issues, "translator_note", key=TranslatorNote.CUT))
    apply_fixes(ticked(issues), book)
    write_epub(book, tmp_path / "out.epub")
    with zipfile.ZipFile(tmp_path / "out.epub") as z:
        c0 = z.read("OEBPS/Text/c0.xhtml").decode()
    ref = '<sup><a href="#sift-tn{0}" id="sift-tnref{0}" epub:type="noteref">{0}</a></sup>'
    assert "He called her Oppa" + ref.format(1) + " and she smiled." in c0
    assert "It was a chaebol" + ref.format(2) + ".</p>" in c0
    assert "He summoned a spirit." + ref.format(3) + "</p>" in c0 and "TLN" not in c0
    assert '<a href="#sift-tnref2">2.</a> a family-run group (like a zaibatsu)</p></aside>' in c0
    assert c0.count('epub:type="footnote"') == 3
    assert "(Note: the door was locked.)" in c0 and "(A/N: thanks for reading!)" in c0
    assert "<p>TN-42 raised its arm and began.</p><p>The robot (TN-7) froze again.</p>" in c0
    again, left = scan_book(tmp_path / "out.epub")
    assert not [(i.checker.id, i.f.group) for i in ticked(left)]
    assert not found(left, "translator_note")  # the footnotes are not notes to move again


def test_removing_a_translator_note_wins_and_epub2_gets_plain_links(tmp_path):
    path = make_toc_epub(tmp_path / "n.epub", NOTES)
    book, issues = scan_book(path)
    first, line = (found(issues, "translator_note", key=TranslatorNote.CUT)[k] for k in (0, 2))
    apply_fixes([*ticked(issues), first, line], book)  # both choices on two notes: removal wins
    text = "".join(book.docs[0].tree.getroot().itertext())
    assert "He called her Oppa and she smiled." in text and "spirit summoning" not in text
    assert "1. a family-run group" in text  # the one left becomes note 1

    epub2 = tmp_path / "two.epub"
    with zipfile.ZipFile(path) as src, zipfile.ZipFile(epub2, "w") as out:
        for item in src.infolist():
            data = src.read(item)
            out.writestr(
                item, data.replace(b'version="3.0"', b'version="2.0"') if item.filename.endswith(".opf") else data
            )
    book, issues = scan_book(epub2)
    apply_fixes(ticked(issues), book)
    write_epub(book, tmp_path / "two.out.epub")
    with zipfile.ZipFile(tmp_path / "two.out.epub") as z:
        c0 = z.read("OEBPS/Text/c0.xhtml").decode()
    assert '<sup><a href="#sift-tn1" id="sift-tnref1">1</a></sup>' in c0 and "epub:" not in c0
    assert (
        '<div id="sift-tn1" class="footnote"><p><a href="#sift-tnref1">1.</a> Oppa means older brother</p></div>' in c0
    )


def test_a_note_in_a_removed_paragraph_leaves_no_footnote_behind(tmp_path):
    """A weaker check's 'remove this paragraph' survives the scan beside a note in it: no dangling links."""
    book, issues = scan_book(make_toc_epub(tmp_path / "n.epub", NOTES))
    note = next(i for i in found(issues, "translator_note", key=TranslatorNote.MOVE) if "Oppa" in i.para.text)
    gone = Issue(-1, note.checker, note.para, Finding(0, len(note.para.text), None, "x", op=Op.REMOVE_BLOCK), "", True)
    apply_fixes([*ticked(issues), gone], book)
    write_epub(book, tmp_path / "out.epub")
    with zipfile.ZipFile(tmp_path / "out.epub") as z:
        c0 = z.read("OEBPS/Text/c0.xhtml").decode()
    assert "Oppa" not in c0 and c0.count('epub:type="footnote"') == 2
    refs = re.findall(r'href="#(sift-tn(?:ref)?\d+)"', c0)
    assert refs and all(f'id="{r}"' in c0 for r in refs)  # every link has its target
