"""The 'Titles & chapters' checks: scraper titles and authors, chapter headings, contents labels,
duplicate and missing chapters."""

from __future__ import annotations

import zipfile

import pytest
from lxml import etree

from samples import HEAD, TAIL, found, make_messy_epub, scan_chapter
from sift.clean.apply import apply_fixes
from sift.clean.headings import clean_heading, heading_key
from sift.common.config import Config
from sift.common.textutil import EM_DASH
from sift.detect.scan import scan
from sift.epub.book import EpubBook
from sift.epub.metadata import OPF, clean_title, is_placeholder_author, read_metadata
from sift.epub.writer import write_epub


@pytest.fixture()
def messy(tmp_path):
    book = EpubBook(make_messy_epub(tmp_path / "messy.epub"))
    book.load("en")
    return book, scan(book, Config(lang="en", spelling=False))


@pytest.mark.parametrize(
    "title, cleaned",
    [
        ("Shadow Slave Novel Chapters | Light Novel World", "Shadow Slave"),
        ("Overgeared - NovelFull", "Overgeared"),
        ("NovelFull - Overgeared", "Overgeared"),
        ("Read Lord of the Mysteries Online Free", "Lord of the Mysteries"),
        ("Mother of Learning | Royal Road", "Mother of Learning"),
        ("Lord of Mysteries (Web Novel)", "Lord of Mysteries"),
        # red herrings: real titles stay as they are
        ("Reverend Insanity", "Reverend Insanity"),
        ("Spider-Man - Homecoming", "Spider-Man - Homecoming"),
        ("The Chapters of Life", "The Chapters of Life"),
        ("Kafka on the Shore: A Novel", "Kafka on the Shore: A Novel"),
        ("Light Novel World", "Light Novel World"),  # nothing left after cleaning: keep it
    ],
)
def test_clean_title(title, cleaned):
    assert clean_title(title) == cleaned


def test_placeholder_authors():
    assert all(map(is_placeholder_author, ["<unknown>", "Unknown Author", "N/A", "novelfull.com", ""]))
    assert all(map(is_placeholder_author, ["ePub created by Goldenagato", "Scanned by Gorgon776"]))
    assert not any(map(is_placeholder_author, ["Gu Zhen Ren", "Anonymous", "Guiltythree", "Bypass Creations"]))


def test_heading_helpers():
    assert heading_key("1: Nightmare Begins") == heading_key("Chapter 1: nightmare begins!")
    assert heading_key("Chapter 880 - Fearsome!") == heading_key("Chapter 880: Fearsome!")
    assert heading_key("Chapter 2") != heading_key("Chapter 2: Rain")
    assert clean_heading("Chapter 2255 - : Painful Sale") == "Chapter 2255 - Painful Sale"
    assert clean_heading("Chapter 2257: - Salt Water Liver") == "Chapter 2257: Salt Water Liver"
    assert clean_heading("Temple [Correct title]") == "Temple"
    assert clean_heading("One vs Seven (1/4)") == "One vs Seven (1/4)"  # part numbers stay


def test_findings(messy):
    _, issues = messy
    assert {i.replacement for i in found(issues, "scraper_title")} == {"Long Road"}
    assert len(found(issues, "scraper_title")) == 2  # package title and toc.ncx title
    assert [i.f.op for i in found(issues, "placeholder_author")] == ["remove_meta"]
    repeated = {i.para.doc.label: i.original for i in found(issues, "repeated_heading")}
    assert repeated == {"ch1.xhtml": "Chapter 1: Dawn", "ch2.xhtml": "Chapter 2: Rain"}  # not ch7's quote of ch1
    labels = {i.original: i.replacement for i in found(issues, "toc_label")}
    assert labels["1: Dawn"] == "Chapter 1: Dawn"
    assert labels["Chapter 2 -  Rain"] == "Chapter 2 - Rain"
    assert labels["Chapter 5: - Calm [Correct title]"] == "Chapter 5: Calm"
    assert "Chapter 4 - Storm Again" not in labels  # already matches
    messy_titles = {(i.para.doc.label, i.f.group) for i in found(issues, "heading_cleanup") if not i.para.meta}
    assert ("ch3.xhtml", "doubled separator after chapter number") in messy_titles
    assert ("ch5.xhtml", "note [Correct title]") in messy_titles
    dup = found(issues, "duplicate_chapter")
    assert [(i.para.doc.label, i.f.op, i.default) for i in dup] == [("ch4.xhtml", "remove_doc", True)]
    gap = found(issues, "missing_chapters")
    assert [(i.para.doc.label, i.f.op) for i in gap] == [("ch7.xhtml", "note")]
    assert "Chapter(s) 6 missing (1)" in gap[0].f.message


def test_apply_and_write(messy, tmp_path):
    book, issues = messy
    applied, skipped = apply_fixes([i for i in issues if i.default and i.fixable], book)
    assert not skipped
    out = tmp_path / "clean.epub"
    write_epub(book, out)
    clean = EpubBook(out)
    meta = read_metadata(clean)
    assert (meta.title, meta.authors) == ("Long Road", [])
    opf = etree.fromstring(clean.data[clean.opf_path])
    assert not [m for m in opf.iter(f"{OPF}meta") if m.get("refines") == "#a1"]  # its role is gone too
    assert "OEBPS/Text/ch4.xhtml" not in clean.data and len(clean.spine) == 5
    ncx = clean.data["OEBPS/toc.ncx"].decode()
    for text in ("<text>Long Road</text>", "<text>Chapter 1: Dawn</text>", "<text>Chapter 3 - Storm</text>"):
        assert text in ncx
    assert "Storm Again" not in ncx and "Correct title" not in ncx
    assert "Storm Again" not in clean.data["OEBPS/nav.xhtml"].decode()
    ch1 = clean.data["OEBPS/Text/ch1.xhtml"].decode()
    assert ch1.count("Chapter 1: Dawn") == 1
    assert "<p>Chapter 1: Dawn</p>" in clean.data["OEBPS/Text/ch7.xhtml"].decode()  # a quote, not a repeat
    with zipfile.ZipFile(out) as zf:
        assert zf.testzip() is None


def test_duplicate_needs_the_book(messy):
    _, issues = messy
    dup = found(issues, "duplicate_chapter")
    applied, skipped = apply_fixes(dup)  # no book given: chapter removal is skipped, not crashed
    assert not applied and "not removed" in skipped[0]


def test_label_keeps_a_better_dash():
    from types import SimpleNamespace

    from sift.checkers.chapters import TocLabel

    def findings(label, title):
        block = object()
        checker = TocLabel()
        checker.targets = {id(block): SimpleNamespace(text=title)}
        para = SimpleNamespace(meta=True, role=None, block=block, virtual=False, text=label)
        return list(checker.check(para))

    assert not findings("Chapter 1: Ep. 22 – Three Promises", "Chapter 1: Ep. 22 - Three Promises")
    assert findings("1: Three Promises", "Chapter 1: Three Promises")  # red herring: real format fix


def test_bare_number_line_repeats_the_heading(tmp_path):
    h = "<h2>Chapter 1014: The Fall Of Falcon Scott (32)</h2>"
    _, issues = scan_chapter(
        tmp_path / "a.epub", HEAD + h + "<p>1014 The Fall of Falcon Scott (32)</p><p>Story.</p>" + TAIL
    )
    (hit,) = found(issues, "repeated_heading")
    assert hit.default and hit.original == "1014 The Fall of Falcon Scott (32)"
    for k, other in enumerate(
        ("1015 The Fall of Falcon Scott (32)", "1014 The Fall of Falcon Scott (33)", "1014 soldiers died.")
    ):
        _, issues = scan_chapter(tmp_path / f"{k}.epub", HEAD + h + f"<p>{other}</p><p>Story.</p>" + TAIL)
        assert not found(issues, "repeated_heading")


@pytest.mark.parametrize(
    "title, line, ticked",
    [
        ("Chapter 3: Days Later", "3 days later.", False),  # story lines that echo the title
        ("Chapter 3: Days Later", "\u201c3 days later\u2026\u201d", False),
        ("Chapter 3: Days Later", '"3 days later', False),
        ("Chapter 3: Days Later", "3 days later...", False),
        ("Chapter 3: Days Later", "3 days later" + EM_DASH, False),
        ("Chapter 2: Men Died", "2 men died!", False),
        ("Chapter 2: Men Died.", "2 men died?!", False),
        ("Chapter 2: Men Died!", "2 Men Died!", True),
        ("Chapter 3: Days Later", "3 Days Later", True),
        ("Chapter 3: Days Later", "3 Days Later [Edited]", True),
        ('Chapter 3: "Days Later"', '3 "Days Later"', True),
        ("Chapter 7: The Fall (32)", "7 The Fall (32)", True),
        ("Chapter 3: Days Later", "Chapter 3: Days Later.", True),  # has "Chapter": never a story line
    ],
)
def test_a_story_line_that_echoes_the_title_is_not_ticked(tmp_path, title, line, ticked):
    _, issues = scan_chapter(tmp_path / "a.epub", HEAD + f"<h2>{title}</h2><p>{line}</p><p>Story.</p>" + TAIL)
    (hit,) = found(issues, "repeated_heading")
    assert hit.default == ticked


def test_a_number_only_title_is_not_repeated_by_a_line_starting_with_it(tmp_path):
    _, issues = scan_chapter(tmp_path / "a.epub", HEAD + "<h2>Chapter 5</h2><p>5 soldiers died.</p>" + TAIL)
    assert not found(issues, "repeated_heading")
