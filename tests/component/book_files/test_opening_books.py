"""Opening books: broken files, DRM, language tags, output names."""

from __future__ import annotations

import pytest

from samples import found, make_epub
from sift.common.errors import EpubError
from sift.common.textutil import normalize_lang
from sift.epub.book import EpubBook
from sift.epub.writer import output_path


def test_loose_html_chapter_is_read_as_html(scanned):
    book, _, _ = scanned
    assert [(d.href, d.html) for d in book.docs if d.in_spine] == [
        ("OEBPS/Text/ch1.xhtml", False),
        ("OEBPS/Text/ch2.xhtml", True),  # "<p>Unclosed <em>tag</p>" is not XML, but it is HTML
    ]
    assert any("loose HTML" in e and "ch2.xhtml" in e for e in book.errors)
    assert book.language == "en"


def test_unreadable_document_is_skipped_not_fatal(tmp_path):
    import zipfile

    made = make_epub(tmp_path / "made.epub")
    path = tmp_path / "e.epub"
    with zipfile.ZipFile(made) as zin, zipfile.ZipFile(path, "w") as zout:
        for info in zin.infolist():  # an empty chapter is neither XML nor HTML
            zout.writestr(info, b"" if info.filename.endswith("ch2.xhtml") else zin.read(info))
    book = EpubBook(path)
    book.load("en")
    assert [d.href for d in book.docs if d.in_spine] == ["OEBPS/Text/ch1.xhtml"]
    assert any("ch2.xhtml" in e and "skipped" in e for e in book.errors)


def test_drm_is_refused(tmp_path):
    enc = (
        b'<encryption xmlns="urn:oasis:names:tc:opendocument:xmlns:container" '
        b'xmlns:enc="http://www.w3.org/2001/04/xmlenc#"><enc:EncryptedData>'
        b'<enc:EncryptionMethod Algorithm="http://www.w3.org/2001/04/xmlenc#aes128-cbc"/>'
        b"</enc:EncryptedData></encryption>"
    )
    with pytest.raises(EpubError, match="DRM"):
        EpubBook(make_epub(tmp_path / "drm.epub", extra={"META-INF/encryption.xml": enc}))


def test_not_a_zip(tmp_path):
    p = tmp_path / "x.epub"
    p.write_text("nope")
    with pytest.raises(EpubError):
        EpubBook(p)


def test_output_path_never_overwrites(tmp_path):
    src = tmp_path / "a.epub"
    src.write_text("x")
    with pytest.raises(EpubError):
        output_path(src, str(src), "epub")
    assert output_path(tmp_path / "a.kepub.epub", None, "epub").name == "a.fixed.epub"


@pytest.mark.parametrize(
    "tag,expected",
    [("en_US", "en-US"), ("EN-us", "en-US"), (" en ", "en"), ("zh_Hant_TW", "zh-Hant-TW"), ("", ""), ("123", "")],
)
def test_normalize_lang(tag, expected):
    assert normalize_lang(tag) == expected


def test_book_language_underscore_keeps_english_checks(web):
    book, cfg, issues = web
    assert book.language == "en-US" and cfg.base_lang == "en"
    assert found(issues, "quote_space")  # an English-only area still runs


def test_document_lookup_follows_removed_files_and_clones(tmp_path):
    book = EpubBook(make_epub(tmp_path / "b.epub"))
    book.load("en")
    first = book.spine[0]
    doc = book.get_doc(first)
    assert doc is book.docs[0] and book.get_doc(first) is doc  # the loaded tree, not a second parse
    copy = book.clone()
    assert copy.get_doc(first) is not doc and copy.get_doc(first) is copy.get_doc(first)
    book.remove_entry(first)
    with pytest.raises(KeyError):  # gone from the book: never handed back from an old index
        book.get_doc(first)
    assert not book.writes_html(first)
