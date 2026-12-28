"""Applying fixes and writing EPUB/KEPUB output."""

from __future__ import annotations

import json
import shutil
import zipfile

import pytest
from lxml import etree

from samples import CH1, CH2_BROKEN, HEAD, TAIL, ZW, found, make_epub
from sift import session
from sift.clean.apply import apply_fixes
from sift.clean.issues import Finding, Issue
from sift.clean.spell import SpellBackend
from sift.common.config import Config
from sift.common.textutil import detection_view
from sift.detect.scan import scan
from sift.epub.book import EpubBook
from sift.epub.kepub import make_kepub, sentence_fragments
from sift.epub.writer import output_path, write_epub
from sift.session import ScanOptions


def test_apply_everything_and_roundtrip(scanned, tmp_path):
    book, _, issues = scanned
    for i in issues:  # simulate a user typing a spelling fix
        if i.f.group == "zarquon":
            i.custom = "Zarquon"
    applied, skipped = apply_fixes(issues)
    assert applied
    out = tmp_path / "out.epub"
    write_epub(book, out)
    with zipfile.ZipFile(out) as zf:
        first = zf.infolist()[0]
        assert first.filename == "mimetype" and first.compress_type == zipfile.ZIP_STORED
        assert zf.read("OEBPS/Styles/s.css") == b"p{text-indent:1em}"
        assert zf.read("OEBPS/Text/ch2.xhtml") == CH2_BROKEN.encode()  # untouched, byte-identical
        root = etree.fromstring(zf.read("OEBPS/Text/ch1.xhtml"))
    text = "".join(root.itertext())
    assert "into the room" in text and "receive it" in text and "finally" in text
    assert "Pages 2\u20133" in text and "inside the box" in text and "Ash- worth" not in text
    assert "village and then she stopped" in text  # merged paragraph
    ns = {"x": "http://www.w3.org/1999/xhtml"}
    assert root.xpath("//x:span[@id='cont']", namespaces=ns)  # merged paragraph's id kept
    assert root.xpath("//x:p[@id='anchor1']", namespaces=ns)  # link target never removed
    assert root.xpath("//x:em[text()='hello']", namespaces=ns)  # markup preserved
    assert "come\ncome" not in text and root.xpath("count(//x:br)", namespaces=ns) == 2


def test_overlapping_edits_dont_corrupt(tmp_path):
    ch = HEAD + "<p>word  , next</p>" + TAIL  # multi_space and space_before overlap
    book = EpubBook(make_epub(tmp_path / "b.epub", ch1=ch))
    cfg = Config(lang="en")
    cfg.spell = SpellBackend.create(cfg)
    book.load("en")
    issues = scan(book, cfg)
    assert len([i for i in issues if i.original == "  "]) == 1  # one checker owns the span
    para = book.docs[0].paragraphs[0]
    rival = Issue(999, issues[0].checker, para, Finding(3, 6, "X", "rival"), para.text[3:6], True)
    applied, skipped = apply_fixes(issues + [rival])
    assert "".join(para.block.itertext()) == "word, next"
    assert rival not in applied and len(skipped) == 1


def test_stale_tree_is_not_edited(scanned):
    book, _, issues = scanned
    target = found(issues, "ligatures")[0]
    target.para.segments[0].el.text = "changed by someone else"
    applied, skipped = apply_fixes([target])
    assert not applied and skipped


def test_native_kepub(scanned, tmp_path, monkeypatch):
    book, _, issues = scanned
    apply_fixes([i for i in issues if i.default])
    monkeypatch.setattr(shutil, "which", lambda _: None)
    out = output_path(tmp_path / "book.epub", None, "kepub")
    assert out.name == "book.fixed.kepub.epub"
    assert make_kepub(book, out).tool == "built-in converter"
    with zipfile.ZipFile(out) as zf:
        root = etree.fromstring(zf.read("OEBPS/Text/ch1.xhtml"))
    ns = {"x": "http://www.w3.org/1999/xhtml"}
    assert root.xpath("//x:div[@id='book-columns']/x:div[@id='book-inner']", namespaces=ns)
    assert len(root.xpath("//x:span[@class='koboSpan']", namespaces=ns)) > 20


@pytest.mark.parametrize("text", ["Hello world", "Mr. Smith went. He said “hi!” then… left?", "a.\nb", "", "..."])
def test_sentence_split_is_lossless(text):
    assert "".join(sentence_fragments(text)) == text


def test_language_tags_and_toc_fixed(web, tmp_path):
    book, _, issues = web
    lang = found(issues, "lang_tag")
    assert {i.para.doc.label for i in lang} == {"content.opf", "toc.ncx", "ch1.xhtml"}
    toc = [i for i in issues if i.para.doc.label == "toc.ncx" and i.checker.id in ("homoglyph", "stray")]
    assert toc
    apply_fixes([i for i in issues if i.default and i.fixable])
    out = tmp_path / "web.fixed.epub"
    write_epub(book, out)
    with zipfile.ZipFile(out) as zf:
        assert b"<dc:language>en-US</dc:language>" in zf.read("OEBPS/content.opf")
        ncx = zf.read("OEBPS/toc.ncx").decode()
        body = zf.read("OEBPS/Text/ch1.xhtml").decode()
    assert 'xml:lang="en-US"' in ncx and "1013: The Fall" in ncx and "\ufeff" not in ncx
    assert "Chapter 333: In the Belly" in body and "lightnovel" not in detection_view(body)[0]


def test_ri_round_trip_is_well_formed(ri, tmp_path):
    book, _, issues = ri
    applied, skipped = apply_fixes([i for i in issues if i.default and i.fixable])
    out = tmp_path / "ri.fixed.epub"
    write_epub(book, out)
    with zipfile.ZipFile(out) as zf:
        body = zf.read("OEBPS/Text/ch1.xhtml").decode()
    for gone in ("If you find any errors", "COMMENT", "NovelFull", "vipnovel", "webnovel.live", ZW):
        assert gone not in body, gone
    assert "https://novelfull.com/reverend-insanity.html" in body and "Translator" in body


def test_kepubify_output_gets_normal_permissions(tmp_path, monkeypatch):
    fake = tmp_path / "kepubify"  # writes its result readable by the owner only, like the real one
    fake.write_text('#!/bin/sh\ncp "$3" "$2" && chmod 600 "$2"\n')
    fake.chmod(0o755)
    monkeypatch.setattr(shutil, "which", lambda name: str(fake) if name == "kepubify" else None)
    book = EpubBook(make_epub(tmp_path / "b.epub"))
    book.load("en")
    out = tmp_path / "b.kepub.epub"
    assert make_kepub(book, out).tool == "kepubify"
    plain = tmp_path / "plain"
    plain.write_bytes(b"")
    assert out.stat().st_mode & 0o777 == plain.stat().st_mode & 0o777


@pytest.mark.needs_kepubify
def test_real_kepubify_makes_a_kobo_book(tmp_path):
    book = EpubBook(make_epub(tmp_path / "b.epub"))
    book.load("en")
    out = tmp_path / "b.kepub.epub"
    assert make_kepub(book, out).tool == "kepubify"
    with zipfile.ZipFile(out) as z:
        assert z.testzip() is None and z.namelist()[0] == "mimetype"
        pages = [z.read(n) for n in z.namelist() if n.endswith(".xhtml")]
    assert any(b"koboSpan" in p for p in pages)  # Kobo's sentence spans: page turns and highlights work


def test_blank_page_is_left_out_when_a_cover_comes_first(tmp_path, monkeypatch):
    from sift.epub import kepub

    fake = tmp_path / "kepubify"
    fake.write_text('#!/bin/sh\necho "$@" >> "$(dirname "$0")/args"\nfor last; do :; done\ncp "$last" "$2"\n')
    fake.chmod(0o755)
    monkeypatch.setattr(shutil, "which", lambda name: str(fake) if name == "kepubify" else None)
    book = EpubBook(make_epub(tmp_path / "b.epub"))
    book.load("en")
    assert not kepub.starts_with_cover(book)  # red herring: a chapter first keeps kepubify's blank page
    make_kepub(book, tmp_path / "plain.kepub.epub")
    book.spine.insert(0, "OEBPS/Text/Cover.xhtml")  # non-linear or not, it is what opens first
    assert kepub.starts_with_cover(book)
    make_kepub(book, tmp_path / "cover.kepub.epub")
    first, second = (tmp_path / "args").read_text().splitlines()
    assert "--no-add-dummy-titlepage" not in first and "--no-add-dummy-titlepage" in second


def test_empty_files_are_reported(tmp_path):
    book = EpubBook(make_epub(tmp_path / "b.epub", extra={"OEBPS/Images/blank.svg": b""}))
    book.media_types["OEBPS/Images/blank.svg"] = "image/svg+xml"
    book.load("en")
    assert [e for e in book.errors if "empty file" in e] == ["OEBPS/Images/blank.svg: empty file listed in the book"]


def test_change_log_shows_the_sentence(tmp_path):
    import json

    from samples import scan_chapter
    from sift.clean.apply import apply_fixes
    from sift.session import Outcome, write_log

    book, issues = scan_chapter(tmp_path / "b.epub", CH1)
    the = next(i for i in issues if i.checker.id == "repeat" and "room" in i.para.text)
    applied, _ = apply_fixes([the], book)
    write_log(tmp_path / "log.json", Outcome(applied, [], [], [], "test"))
    assert (
        "walked into the[ the → ] room"
        in json.loads((tmp_path / "log.json").read_text("utf-8"))["applied"][0]["context"]
    )


def test_cover_names_are_whole_words(tmp_path):
    from sift.epub import kepub

    book = EpubBook(make_epub(tmp_path / "b.epub"))
    for name, cover in [
        ("cover.xhtml", True),
        ("Text/Cover1.xhtml", True),
        ("titlepage.xhtml", True),
        ("Discovery.xhtml", False),  # red herrings: chapters
        ("recovery_01.xhtml", False),
        ("subtitle.xhtml", False),
    ]:
        book.spine[0] = name
        assert kepub.starts_with_cover(book) is cover, name


def test_snippets_say_something_for_merges_and_empty_paragraphs(tmp_path):
    from types import SimpleNamespace

    from sift.clean.issues import Issue

    doc = SimpleNamespace(paragraphs=[SimpleNamespace(text="the last words of"), SimpleNamespace(text="the sentence.")])

    def issue(text, op):
        para = SimpleNamespace(doc=doc, index=0, text=text)
        f = SimpleNamespace(start=len(text), end=len(text), op=op, replacement=None)
        return Issue(0, None, para, f, "", False)

    assert "words of [joins the next paragraph] the sentence." in issue("the last words of", "merge_next").snippet()
    assert issue("  ", "note").snippet() == "(empty paragraph)"


def test_a_kepub_cleaned_again_keeps_one_set_of_kobo_markup(tmp_path, monkeypatch):
    """kepubify run on a KEPUB added a second 'kobostylehacks' block to every page (EPUBCheck doubled)."""
    first = tmp_path / "b.kepub.epub"
    book = EpubBook(make_epub(tmp_path / "b.epub"))
    book.load("en")
    make_kepub(book, first)  # kepubify hidden: the built-in converter
    fake = tmp_path / "kepubify"
    fake.write_text('#!/bin/sh\ntouch "$(dirname "$0")/called"\nfor last; do :; done\ncp "$last" "$2"\n')
    fake.chmod(0o755)
    monkeypatch.setattr(shutil, "which", lambda name: str(fake) if name == "kepubify" else None)
    again = EpubBook(first)
    again.load("en")
    assert make_kepub(again, tmp_path / "again.kepub.epub").tool == "built-in converter"
    assert not (tmp_path / "called").exists()
    with zipfile.ZipFile(tmp_path / "again.kepub.epub") as z:
        pages = [z.read(n).decode() for n in z.namelist() if n.endswith(".xhtml") and "koboSpan" in z.read(n).decode()]
    assert pages and all(p.count("div#book-inner {") == 1 and p.count('id="book-columns"') == 1 for p in pages)
    plain = EpubBook(make_epub(tmp_path / "c.epub"))
    plain.load("en")
    assert make_kepub(plain, tmp_path / "c.kepub.epub").tool == "kepubify"  # a plain EPUB still gets kepubify


def test_a_converted_page_without_text_is_not_wrapped_twice():
    from sift.epub.book import xml_parser
    from sift.epub.kepub import kepubify_tree

    page = etree.fromstring(
        '<html xmlns="http://www.w3.org/1999/xhtml"><head/><body><div id="book-columns"><div id="book-inner">'
        '<svg xmlns="http://www.w3.org/2000/svg"/></div></div></body></html>',
        xml_parser(),
    ).getroottree()
    before = etree.tostring(page)
    kepubify_tree(page)
    assert etree.tostring(page) == before


def test_both_ways_of_saving_write_the_book_and_its_change_log(tmp_path):
    src = make_epub(tmp_path / "A.epub", ch1=CH1)
    opts = ScanOptions(no_spelling=True)
    s = session.scan_book(src, opts)
    saved = session.save_beside(s, (s.ticked_ids(), "epub", False), tmp_path / "A.fixed.epub")
    assert saved.path.is_file() and saved.archived is None and saved.details() == []
    assert json.loads(session.log_path(saved.path).read_text("utf-8"))["applied"]

    s = session.scan_book(src, opts)
    saved = session.save_in_library(src, s, (s.ticked_ids(), "epub", False), s.stamp)
    assert (saved.path, saved.archived) == (src, tmp_path / "old" / "A.epub")
    assert json.loads((tmp_path / "old" / "A.epub.changes.json").read_text("utf-8"))["applied"]
