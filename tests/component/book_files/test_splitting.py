"""Splitting a book into volumes: chapter detection, range parsing, and building volumes."""

from __future__ import annotations

import zipfile

import pytest
from lxml import etree

from samples import CH1, make_chapters_epub, make_epub
from sift.epub.book import EpubBook
from sift.epub.metadata import DC, OPF, read_metadata
from sift.epub.split import (
    SplitError,
    build_volume,
    chapter_number,
    plan_volumes,
    read_contents,
    volume_names,
    volume_title,
    write_volumes,
)
from sift.epub.writer import write_epub
from sift.files.library import list_books


@pytest.fixture()
def long_book(tmp_path):
    book = EpubBook(make_chapters_epub(tmp_path / "Long Road.epub", n=12))
    return book, read_contents(book)


@pytest.mark.parametrize(
    "label, number",
    [
        ("Chapter 12: Dawn", 12),
        ("Ch. 7 - Rain", 7),
        ("Episode 3", 3),
        ("1311: Temple of the Nightmare Spell", 1311),
        ("12. Title", 12),
        ("42", 42),
        ("Prologue", None),
        ("2021 was a strange year", None),  # a year in a title is not a chapter number
        ("Side Story", None),
    ],
)
def test_chapter_number(label, number):
    assert chapter_number(label) == number


def test_contents_numbered(long_book):
    _, c = long_book
    assert c.numbered
    assert c.front == ["OEBPS/Text/cover.xhtml", "OEBPS/Text/contents.xhtml"]
    assert [ch.number for ch in c.chapters] == list(range(1, 13))
    assert c.chapters[1].hrefs == ["OEBPS/Text/ch2.xhtml", "OEBPS/Text/side.xhtml"]  # side story stays with ch. 2
    assert c.chapters[0].label == "Chapter 1: Part 1"  # from the table of contents


def test_contents_by_position(tmp_path):
    c = read_contents(EpubBook(make_chapters_epub(tmp_path / "b.epub", n=6, numbered=False)))
    assert not c.numbered
    assert c.front == ["OEBPS/Text/cover.xhtml"]
    assert [ch.number for ch in c.chapters] == list(range(1, 9))  # contents page + 6 chapters + side story


def test_plan_ranges_names_and_open_end(long_book):
    _, c = long_book
    vols, warnings = plan_volumes("1-4: The Start\n5-8\n9-", c)
    assert [(v.first, v.last, v.name) for v in vols] == [(1, 4, "The Start"), (5, 8, ""), (9, 12, "")]
    assert warnings == []
    vols, _ = plan_volumes("1 - 6, 7 to 12", c)  # one line: commas separate volumes
    assert [(v.first, v.last) for v in vols] == [(1, 6), (7, 12)]


def test_plan_every_and_gaps(long_book):
    _, c = long_book
    vols, _ = plan_volumes("every 5", c)
    assert [(v.first, v.last) for v in vols] == [(1, 5), (6, 10), (11, 12)]
    vols, warnings = plan_volumes("1-3, 6-8, 12", c)
    assert len(vols) == 3
    assert warnings == ["Chapters 4-5 (2) are not in any volume.", "Chapters 9-11 (3) are not in any volume."]
    _, warnings = plan_volumes("1-", c)
    assert warnings == ["This makes a single volume with every chapter."]


@pytest.mark.parametrize(
    "spec, message",
    [
        ("", "Enter chapter ranges"),
        ("1-5, 4-12", "overlaps"),
        ("6-12, 1-5", "overlaps or comes before"),
        ("5-2", "backwards"),
        ("1-99", "last chapter is 12"),
        ("50-", "last chapter is 12"),
        ("0", "no chapters"),
        ("first half", "Can't read"),
        ("every 0", "at least 1"),
    ],
)
def test_plan_errors(long_book, spec, message):
    with pytest.raises(SplitError, match=message):
        plan_volumes(spec, long_book[1])


def test_titles_and_names(long_book, tmp_path):
    _, c = long_book
    vols, _ = plan_volumes("1-4: The Start, 5-", c)
    assert volume_title("{title} Vol. {n}", "Long Road", vols[0]) == "Long Road Vol. 1: The Start"
    assert volume_title("{title} ({first}-{last})", "Long Road", vols[1]) == "Long Road (5-12)"
    assert volume_title("{name} [{n}]", "Long Road", vols[0]) == "The Start [1]"
    with pytest.raises(SplitError, match="Title pattern"):
        volume_title("{title} {volume}", "Long Road", vols[0])
    src = tmp_path / "Long Road.kepub.epub"
    assert volume_names(src, 2) == ["Long Road Vol. 1.kepub.epub", "Long Road Vol. 2.kepub.epub"]
    assert volume_names(src, 12)[0] == "Long Road Vol. 01.kepub.epub"


def test_build_volume(long_book, tmp_path):
    book, c = long_book
    vols, _ = plan_volumes("1-4, 5-12", c)
    out = tmp_path / "v2.epub"
    write_epub(build_volume(book, c, vols[1], "Long Road Vol. 2"), out)
    v = EpubBook(out)
    names = set(v.data)
    assert "OEBPS/Text/ch5.xhtml" in names and "OEBPS/Text/ch12.xhtml" in names
    assert not {"OEBPS/Text/ch1.xhtml", "OEBPS/Text/side.xhtml", "OEBPS/Images/map.png"} & names
    assert {"OEBPS/Text/cover.xhtml", "OEBPS/Images/cover.jpg", "OEBPS/Styles/s.css"} <= names
    assert v.spine[:3] == ["OEBPS/Text/cover.xhtml", "OEBPS/Text/contents.xhtml", "OEBPS/Text/ch5.xhtml"]

    opf = etree.fromstring(v.data[v.opf_path])
    ids = [i.text for i in opf.iter(f"{DC}identifier")]
    assert len(ids) == 1 and ids[0].startswith("urn:uuid:") and ids[0] != "urn:uuid:1234"  # ISBN dropped
    assert opf.find(f"{OPF}guide") is None  # its only entry pointed at ch1, and an empty guide is invalid
    meta = read_metadata(v)
    assert (meta.title, meta.series, meta.series_index) == ("Long Road Vol. 2", "Long Road", "2")

    ncx = v.data["OEBPS/toc.ncx"].decode()
    assert "Chapter 4:" not in ncx and "Chapter 5: Part 5" in ncx
    assert 'content="' + ids[0] in ncx  # dtb:uid follows the new id
    orders = [int(x) for x in etree.fromstring(v.data["OEBPS/toc.ncx"]).xpath("//@playOrder")]
    assert orders == list(range(1, len(orders) + 1))

    contents = v.data["OEBPS/Text/contents.xhtml"].decode()
    assert "ch1.xhtml" not in contents and 'href="ch5.xhtml"' in contents  # list items removed
    nav = v.data["OEBPS/nav.xhtml"].decode()
    assert "Text/ch1.xhtml" not in nav and "landmarks" not in nav  # empty landmarks nav removed
    ch5 = v.data["OEBPS/Text/ch5.xhtml"].decode()
    assert "<span>the first chapter</span>" in ch5 and "ch1.xhtml" not in ch5  # dead link -> plain text


def test_first_volume_keeps_its_image_and_side_story(long_book, tmp_path):
    book, c = long_book
    vols, _ = plan_volumes("1-4, 5-", c)
    v = build_volume(book, c, vols[0], "Vol 1")
    assert "OEBPS/Images/map.png" in v.data and "OEBPS/Text/side.xhtml" in v.data
    assert "OEBPS/Text/ch5.xhtml" not in v.data


def test_volumes_differ_and_original_is_untouched(long_book, tmp_path):
    book, c = long_book
    before = book.path.read_bytes()
    vols, _ = plan_volumes("every 4", c)
    outs = [tmp_path / n for n in volume_names(book.path, len(vols))]
    titles = write_volumes(book, c, vols, "{title} Vol. {n}", outs)
    assert titles == ["Long Road Vol. 1", "Long Road Vol. 2", "Long Road Vol. 3"]
    assert book.path.read_bytes() == before
    ids = {read_metadata(EpubBook(o)).identifier for o in outs}
    assert len(ids) == 3
    for o in outs:
        with zipfile.ZipFile(o) as zf:
            assert zf.testzip() is None and zf.namelist()[0] == "mimetype"
    assert [b.series for b in list_books(tmp_path)] == ["Long Road #1", "Long Road #2", "Long Road #3", ""]


def test_book_with_a_broken_chapter_still_splits(tmp_path):
    book = EpubBook(make_epub(tmp_path / "b.epub", ch1=CH1))  # ch2 is not well-formed XML
    c = read_contents(book)
    vols, _ = plan_volumes("1, 2", c)
    outs = [tmp_path / "v1.epub", tmp_path / "v2.epub"]
    write_volumes(book, c, vols, "{title} {n}", outs)
    assert "OEBPS/Text/ch2.xhtml" in EpubBook(outs[1]).data


def test_obfuscated_fonts_are_rekeyed_for_each_volume(tmp_path):
    from sift.epub.obfuscation import ADOBE, IDPF, LENGTH, _xor, font_keys

    made = make_chapters_epub(tmp_path / "made.epub", 4)
    src = tmp_path / "f.epub"
    with zipfile.ZipFile(made) as zin, zipfile.ZipFile(src, "w") as zout:
        for info in zin.infolist():  # give the book a real uuid, which Adobe's scheme needs
            data = zin.read(info).replace(b"urn:uuid:1234", b"urn:uuid:0f8fad5b-d9cb-469f-a165-70867728950e")
            zout.writestr(info, data)
    plain = bytes(range(256)) * 10  # stands in for a font file
    book = EpubBook(src)
    keys = font_keys(book)
    enc = (
        '<encryption xmlns="urn:oasis:names:tc:opendocument:xmlns:container" '
        'xmlns:enc="http://www.w3.org/2001/04/xmlenc#">'
        + "".join(
            f'<enc:EncryptedData><enc:EncryptionMethod Algorithm="{alg}"/><enc:CipherData>'
            f'<enc:CipherReference URI="OEBPS/Fonts/{name}"/></enc:CipherData></enc:EncryptedData>'
            for name, alg in (("a.otf", IDPF), ("b.otf", ADOBE))
        )
        + "</encryption>"
    )
    with zipfile.ZipFile(src, "a") as zf:
        zf.writestr("META-INF/encryption.xml", enc)
        zf.writestr("OEBPS/Fonts/a.otf", _xor(plain, keys[IDPF], LENGTH[IDPF]))
        zf.writestr("OEBPS/Fonts/b.otf", _xor(plain, keys[ADOBE], LENGTH[ADOBE]))
    book = EpubBook(src)
    contents = read_contents(book)
    vols, _ = plan_volumes("1-2, 3-", contents)
    for vol in vols:
        v = build_volume(book, contents, vol, f"Vol {vol.n}")
        new = font_keys(v)
        assert new[IDPF] != keys[IDPF]
        assert _xor(v.data["OEBPS/Fonts/a.otf"], new[IDPF], LENGTH[IDPF]) == plain
        assert _xor(v.data["OEBPS/Fonts/b.otf"], new[ADOBE], LENGTH[ADOBE]) == plain


def test_a_nav_page_last_in_the_spine_goes_in_every_volume(tmp_path):
    """Lord of the Mysteries lists nav.xhtml after the last chapter: volumes 1-7 lost it (EPUBCheck RSC-005)."""
    book = EpubBook(make_chapters_epub(tmp_path / "Nav Last.epub", n=6, nav_last=True))
    contents = read_contents(book)
    assert "OEBPS/nav.xhtml" in contents.front and all("nav" not in h for c in contents.chapters for h in c.hrefs)
    vols, _ = plan_volumes("1-3, 4-", contents)
    outs = [tmp_path / "one.epub", tmp_path / "two.epub"]
    write_volumes(book, contents, vols, "{title} Vol. {n}", outs)
    for out in outs:
        v = EpubBook(out)
        assert v.nav_href == "OEBPS/nav.xhtml" and v.spine[-1] == "OEBPS/nav.xhtml"
        with zipfile.ZipFile(out) as z:
            nav = z.read("OEBPS/nav.xhtml").decode()
        kept = [h for h in v.spine if "/ch" in h]
        assert all(h.split("OEBPS/")[1] in nav for h in kept)  # its links point at this volume's chapters only
        assert "ch5" not in nav if out.name == "one.epub" else "ch2" not in nav
