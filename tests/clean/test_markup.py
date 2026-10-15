"""Optional page-structure repair."""

from __future__ import annotations

import zipfile
from collections import Counter

from lxml import etree

from samples import CONTAINER, HEAD, TAIL, XHTML11, make_epub
from sift.clean.markup import MarkupFix, markup_summary, repair_markup
from sift.epub.book import EpubBook
from sift.epub.prune import unlink
from sift.epub.writer import write_epub


def test_markup_dry_run_reports_everything(markup_book):
    kinds = Counter(f.kind for f in repair_markup(markup_book, apply=False))
    assert kinds["website navigation bar removed"] == 1
    assert kinds["HTML5-only tag in an older-format chapter"] == 2  # section, article
    assert kinds["block nested inside a heading or paragraph"] == 1
    assert kinds["dead footnote marker removed (the note isn't in the book)"] == 1
    assert kinds["broken link repaired"] == 1 and kinds["dead link turned into plain text"] == 1
    assert kinds["obsolete align attribute"] == 1
    assert kinds["attribute not allowed in this format"] == 2  # role, data-*
    assert not markup_book.docs[0].dirty  # dry run changes nothing


def test_markup_repair_result(markup_book, tmp_path):
    fixes = repair_markup(markup_book, apply=True)
    assert fixes and not repair_markup(markup_book, apply=False)  # idempotent: nothing left
    out = tmp_path / "m.fixed.epub"
    write_epub(markup_book, out)
    with zipfile.ZipFile(out) as zf:
        body = zf.read("OEBPS/Text/ch1.xhtml").decode()
    assert body.count("Soaring Cultivation") == 1  # duplicate title gone
    for tag in (
        "<nav",
        "<section",
        "<article",
        "<h3><div",
        "chrome-extension",
        "file:",
        "role=",
        "data-report",
        'align="',
    ):
        assert tag not in body, tag
    assert "one watery chapter, it is famous!" in body  # [1] removed, text kept
    assert '<a href="#here">this part</a>' in body and "and that link." in body
    assert 'style="text-align: left"' in body and "The sea surged." in body
    assert '<span><img src="../Images/a.jpg" alt=""/></span>' in body
    assert '<a href="https://example.com/">COMMENT</a>' in body  # real links untouched


def test_markup_epub3_keeps_html5_tags(tmp_path):
    ch = HEAD + "<h1>Ch 1</h1><nav><p>Ch 1</p></nav><section><p>Text.</p></section>" + TAIL
    path = make_epub(tmp_path / "e3.epub", ch1=ch)  # OPF version 3.0, HTML5 doctype
    book = EpubBook(path)
    book.load("en")
    kinds = {f.kind for f in repair_markup(book, apply=False) if f.doc.endswith("ch1.xhtml")}
    assert kinds == {"website navigation bar removed"}  # <section> is valid HTML5


def test_markup_summary_text():
    fixes = [MarkupFix("a", "k1", ""), MarkupFix("a", "k1", ""), MarkupFix("b", "k2", "")]
    assert markup_summary(fixes) == "3 problem(s) in 2 chapter(s):\n  • k1 ×2\n  • k2 ×1"
    assert markup_summary([]) == ""


NCX2 = """<?xml version="1.0" encoding="utf-8"?>
<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1"><head><meta name="dtb:uid" content="x"/></head>
<docTitle><text>T</text></docTitle><navMap>
<navPoint id="488eeaf8-8a6c" playOrder="1"><navLabel><text>One</text></navLabel><content src="Text/ch1.xhtml"/></navPoint>
<navPoint id="np2" playOrder="2"><navLabel><text>Gone</text></navLabel><content src="Text/gone.xhtml"/></navPoint>
</navMap></ncx>"""


OPF_NCX = """<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="2.0" unique-identifier="id">
<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:identifier id="id">x</dc:identifier>
<dc:title>T</dc:title><dc:language>en</dc:language></metadata>
<manifest><item id="c1" href="Text/ch1.xhtml" media-type="application/xhtml+xml"/>
<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/></manifest>
<spine toc="ncx"><itemref idref="c1"/></spine></package>"""


def _legacy_book(tmp_path, body):
    path = tmp_path / "old.epub"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("mimetype", "application/epub+zip")
        zf.writestr("META-INF/container.xml", CONTAINER)
        zf.writestr("OEBPS/content.opf", OPF_NCX)
        zf.writestr("OEBPS/toc.ncx", NCX2)
        zf.writestr("OEBPS/Text/ch1.xhtml", XHTML11 + body + "</body></html>")
    book = EpubBook(path)
    book.load("en")
    return book


def test_obsolete_tags_ncx_ids_and_missing_files(tmp_path):
    body = (
        "<p>A <strike>struck</strike> and <u>underlined</u> word.</p><center>Mid</center>"
        '<p><font color="red" face="x">Red</font>, <a href="gone.xhtml">a dead link</a>, <a href="ch1.xhtml">ok</a>.</p>'
    )
    book = _legacy_book(tmp_path, body)
    kinds = Counter(f.kind for f in repair_markup(book, apply=False))
    assert kinds["obsolete presentational tag"] == 4  # strike, u, center, font
    assert kinds["invalid id in the contents"] == 1  # np2 is a valid name
    assert kinds["contents entry or link to a missing file removed"] == 1  # one file, two references
    repair_markup(book, apply=True)
    out = tmp_path / "old.fixed.epub"
    write_epub(book, out)
    with zipfile.ZipFile(out) as zf:
        body, ncx = zf.read("OEBPS/Text/ch1.xhtml").decode(), zf.read("OEBPS/toc.ncx").decode()
    for tag in ("<strike", "<u>", "<center", "<font", "gone.xhtml"):
        assert tag not in body, tag
    assert 'style="text-decoration: line-through"' in body and 'style="color: red"' in body
    assert "a dead link" in body and '<a href="ch1.xhtml">ok</a>' in body  # text kept, good link kept
    assert 'id="id-488eeaf8-8a6c"' in ncx and 'id="np2"' not in ncx and "gone.xhtml" not in ncx


def test_html5_strike_becomes_s_and_u_stays(tmp_path):
    ch = HEAD + "<p>A <strike>struck</strike> and <u>underlined</u> word.</p>" + TAIL
    book = EpubBook(make_epub(tmp_path / "e3.epub", ch1=ch))
    book.load("en")
    repair_markup(book, apply=True)
    body = etree.tostring(book.docs[0].tree).decode()
    assert "<s " in body and "<u>underlined</u>" in body  # <u> is valid HTML5


def test_entries_of_a_removed_chapter_are_not_reported_missing(tmp_path):
    book = _legacy_book(tmp_path, "<p>Text.</p>")
    unlink(book, {"OEBPS/Text/gone.xhtml"})  # what removing that chapter already did
    assert not [f for f in repair_markup(book, apply=False) if "missing" in f.kind]
