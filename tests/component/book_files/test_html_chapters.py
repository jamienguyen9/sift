"""Chapters written as loose HTML: read them, fix them, and write them the way the book declares them."""

from __future__ import annotations

import zipfile

import pytest
from lxml import etree

from samples import CONTAINER
from sift.clean.markup import repair_markup
from sift.common.config import Config
from sift.detect.scan import scan
from sift.epub.book import EpubBook, xml_parser
from sift.epub.kepub import make_kepub
from sift.epub.writer import write_epub

LOOSE = (
    "<html><head><title>One</title></head><body>"
    "<h1>Chapter 1</h1><p>He  waited.<br>Then Tom & Jerry left<p>The end."
    '<div><svg viewBox="0 0 600 800"><image xlink:href="../Images/c.jpg"/></svg></div>'
    "</body></html>"
)


def html_book(path, media_type="application/xhtml+xml", version="3.0"):
    opf = f"""<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="{version}" unique-identifier="id">
<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:identifier id="id">x</dc:identifier>
<dc:title>T</dc:title><dc:language>en</dc:language></metadata>
<manifest><item id="c1" href="Text/ch1.html" media-type="{media_type}"/></manifest>
<spine><itemref idref="c1"/></spine></package>"""
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("mimetype", "application/epub+zip")
        zf.writestr("META-INF/container.xml", CONTAINER)
        zf.writestr("OEBPS/content.opf", opf)
        zf.writestr("OEBPS/Text/ch1.html", LOOSE)
    return path


def cleaned(path, tmp_path, fmt="epub", repair=False):
    book = EpubBook(path)
    book.load("en")
    issues = scan(book, Config(lang="en", spelling=False))
    from sift.clean.apply import apply_fixes

    applied, _ = apply_fixes([i for i in issues if i.default and i.fixable], book)
    assert applied, "the HTML chapter's text should be checked like any other"
    if repair:
        repair_markup(book, apply=True)
    out = tmp_path / ("out.kepub.epub" if fmt == "kepub" else "out.epub")
    make_kepub(book, out) if fmt == "kepub" else write_epub(book, out)
    with zipfile.ZipFile(out) as zf:
        return zf.read("OEBPS/Text/ch1.html").decode(), zf.read("OEBPS/content.opf").decode()


def test_loose_html_declared_xhtml_is_written_as_xhtml(tmp_path):
    chapter, opf = cleaned(html_book(tmp_path / "b.epub"), tmp_path)
    root = etree.fromstring(chapter.encode(), xml_parser())  # now valid XML
    assert etree.QName(root).namespace == "http://www.w3.org/1999/xhtml"
    assert "He waited." in chapter and "Tom &amp; Jerry" in chapter and "<br/>" in chapter
    assert 'viewBox="0 0 600 800"' in chapter  # SVG names keep their case (covers scale right)
    assert 'href="Text/ch1.html"' in opf  # same file name, nothing to relink


def test_html_declared_text_html_stays_html_in_an_epub(tmp_path):
    chapter, opf = cleaned(html_book(tmp_path / "b.epub", "text/html"), tmp_path)
    assert chapter.startswith("<!DOCTYPE html>") and "<?xml" not in chapter and "<br>" in chapter
    assert "He waited." in chapter and 'media-type="text/html"' in opf


@pytest.mark.parametrize("fmt, repair", [("kepub", False), ("epub", True)])
def test_kepub_and_repair_write_xhtml(tmp_path, fmt, repair):
    chapter, opf = cleaned(html_book(tmp_path / "b.epub", "text/html"), tmp_path, fmt, repair)
    etree.fromstring(chapter.encode(), xml_parser())
    assert 'media-type="application/xhtml+xml"' in opf and 'media-type="text/html"' not in opf


def test_untouched_html_chapter_keeps_its_bytes(tmp_path):
    book = EpubBook(html_book(tmp_path / "b.epub"))
    book.load("en")
    out = tmp_path / "out.epub"
    write_epub(book, out)
    with zipfile.ZipFile(out) as zf:
        assert zf.read("OEBPS/Text/ch1.html").decode() == LOOSE


def test_epub2_gets_the_xhtml_11_doctype(tmp_path):
    chapter, _ = cleaned(html_book(tmp_path / "b.epub", version="2.0"), tmp_path)
    assert "XHTML 1.1" in chapter


def test_missing_head_gets_a_title(tmp_path):
    from sift.epub.htmlparse import parse_html, to_xhtml

    out = to_xhtml(parse_html(b"<h2>Chapter 9</h2><p>text"), True).decode()
    assert "<head><title>Chapter 9</title></head>" in out


def test_absurdly_deep_nesting_is_refused():
    from sift.epub.htmlparse import parse_html

    with pytest.raises(ValueError, match="nested"):
        parse_html(b"<body>" + b"<div>" * 2000 + b"x" + b"</div>" * 2000)


def test_loose_contents_page_is_converted_when_sending_kepub(tmp_path):
    from samples import make_chapters_epub
    from sift.device.reader import Reader, send

    made = make_chapters_epub(tmp_path / "made.epub", 3)
    src = tmp_path / "b.epub"
    with zipfile.ZipFile(made) as zin, zipfile.ZipFile(src, "w") as zout:
        for info in zin.infolist():
            data = zin.read(info)
            zout.writestr(info, data.replace(b"</nav>", b"</nav><br>") if info.filename.endswith("nav.xhtml") else data)
    device = tmp_path / "kobo"
    device.mkdir()
    dest, _, _ = send(src, Reader(device, "Kobo"), as_kepub=True)  # a fresh book that never loaded the nav
    with zipfile.ZipFile(dest) as zf:
        etree.fromstring(zf.read("OEBPS/nav.xhtml"), xml_parser())  # valid XHTML now
