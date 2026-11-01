"""Reading, checking and writing book metadata (EPUB 2 and EPUB 3)."""

from __future__ import annotations

import zipfile

import pytest
from lxml import etree

from samples import JPEG, PNG, make_meta_epub
from sift.epub.book import EpubBook
from sift.epub.metadata import (
    DC,
    OPF,
    MetadataError,
    apply_metadata,
    parse_assignments,
    read_metadata,
    validate,
    with_changes,
)
from sift.epub.writer import write_epub


def save_and_reopen(book: EpubBook, tmp_path) -> EpubBook:
    out = tmp_path / "out.epub"
    write_epub(book, out)
    return EpubBook(out)


def opf_root(book: EpubBook) -> etree._Element:
    return etree.fromstring(book.data[book.opf_path])


@pytest.mark.parametrize("version", [2, 3])
def test_read(tmp_path, version):
    meta = read_metadata(EpubBook(make_meta_epub(tmp_path / "b.epub", version)))
    assert meta.title == "Old Title"
    assert meta.authors == ["Jane Doe"]  # the illustrator / translator is not an author
    assert (meta.series, meta.series_index) == ("Saga", "2")
    assert meta.language == "en"
    assert meta.cover == "OEBPS/Images/cover.jpg"
    assert meta.identifier.startswith("urn:")


@pytest.mark.parametrize("version", [2, 3])
def test_edit_round_trip(tmp_path, version):
    book = EpubBook(make_meta_epub(tmp_path / "b.epub", version))
    new = with_changes(
        read_metadata(book),
        {
            "title": "New Title",
            "authors": "Ann Author & Bob Writer",
            "series": "Epic",
            "series_index": "3.5",
            "language": "en_GB",
            "publisher": "Small Press",
            "date": "2024-05-31",
            "tags": "Fantasy, Adventure, ",
            "description": "A story.",
        },
    )
    changes = apply_metadata(book, new)
    assert any(c.startswith("title: Old Title → New Title") for c in changes)
    again = save_and_reopen(book, tmp_path)
    meta = read_metadata(again)
    assert meta.title == "New Title"
    assert meta.authors == ["Ann Author", "Bob Writer"]
    assert (meta.series, meta.series_index) == ("Epic", "3.5")
    assert meta.language == "en-GB"  # normalized to a proper language tag
    assert (meta.publisher, meta.date, meta.description) == ("Small Press", "2024-05-31", "A story.")
    assert meta.subjects == ["Fantasy", "Adventure"]
    # the other creator is kept, with its role
    names = [c.text for c in opf_root(again).iter(f"{DC}creator")]
    assert ("Ivy Painter" if version == 2 else "Tom Translator") in names
    # toc.ncx follows the title and language
    ncx = again.data["OEBPS/toc.ncx"].decode()
    assert "<text>New Title</text>" in ncx and 'xml:lang="en-GB"' in ncx
    # calibre series metas are written for both versions (Kobo and calibre read them)
    metas = {m.get("name"): m.get("content") for m in opf_root(again).iter(f"{OPF}meta") if m.get("name")}
    assert metas["calibre:series"] == "Epic" and metas["calibre:series_index"] == "3.5"


def test_epub3_details(tmp_path):
    book = EpubBook(make_meta_epub(tmp_path / "b.epub", 3))
    apply_metadata(book, with_changes(read_metadata(book), {"authors": "Ann Author", "series": ""}))
    root = opf_root(save_and_reopen(book, tmp_path))
    metas = list(root.iter(f"{OPF}meta"))
    modified = next(m.text for m in metas if m.get("property") == "dcterms:modified")
    assert modified != "2000-01-01T00:00:00Z"
    assert not [m for m in metas if m.get("property") in ("belongs-to-collection", "group-position")]
    assert not [m for m in metas if m.get("refines") == "#a1"]  # old author's refines removed
    author = next(c for c in root.iter(f"{DC}creator") if c.text == "Ann Author")
    roles = [m.text for m in metas if m.get("refines") == f"#{author.get('id')}" and m.get("property") == "role"]
    assert roles == ["aut"]


def test_no_change_means_nothing_written(tmp_path):
    book = EpubBook(make_meta_epub(tmp_path / "b.epub", 3))
    assert apply_metadata(book, read_metadata(book)) == []
    assert not book.opf_doc().dirty


@pytest.mark.parametrize(
    "values, message",
    [
        ({"title": "  "}, "title"),
        ({"language": "not a language!"}, "Language"),
        ({"series_index": "three"}, "Series number"),
        ({"date": "31/05/2024"}, "Date"),
        ({"cover": "/no/such/file.jpg"}, "not found"),
    ],
)
def test_validation(tmp_path, values, message):
    meta = read_metadata(EpubBook(make_meta_epub(tmp_path / "b.epub", 3)))
    with pytest.raises(MetadataError, match=message):
        validate(with_changes(meta, values))


def test_cover_must_be_an_image(tmp_path):
    fake = tmp_path / "cover.jpg"
    fake.write_text("not an image")
    meta = read_metadata(EpubBook(make_meta_epub(tmp_path / "b.epub", 3)))
    with pytest.raises(MetadataError, match="JPEG, PNG or GIF"):
        validate(with_changes(meta, {"cover": str(fake)}))


def test_cover_same_type_swaps_bytes(tmp_path):
    img = tmp_path / "new.jpg"
    img.write_bytes(JPEG + b"new")
    book = EpubBook(make_meta_epub(tmp_path / "b.epub", 3))
    apply_metadata(book, with_changes(read_metadata(book), {"cover": str(img)}))
    again = save_and_reopen(book, tmp_path)
    assert again.data["OEBPS/Images/cover.jpg"] == JPEG + b"new"


def test_cover_new_type_updates_references(tmp_path):
    img = tmp_path / "new.png"
    img.write_bytes(PNG)
    book = EpubBook(make_meta_epub(tmp_path / "b.epub", 3))
    changes = apply_metadata(book, with_changes(read_metadata(book), {"cover": str(img)}))
    assert changes == ["cover: OEBPS/Images/cover.jpg → new.png"]
    again = save_and_reopen(book, tmp_path)
    assert "OEBPS/Images/cover.jpg" not in again.data
    assert again.data["OEBPS/Images/cover.png"] == PNG
    assert 'src="../Images/cover.png"' in again.data["OEBPS/Text/cover.xhtml"].decode()
    item = next(i for i in opf_root(again).iter(f"{OPF}item") if i.get("id") == "cov")
    assert (item.get("href"), item.get("media-type")) == ("Images/cover.png", "image/png")
    assert read_metadata(again).cover == "OEBPS/Images/cover.png"


def test_cover_added_when_missing(tmp_path):
    img = tmp_path / "pic.png"
    img.write_bytes(PNG)
    book = EpubBook(make_meta_epub(tmp_path / "b.epub", 2, cover=False))
    assert read_metadata(book).cover == ""
    apply_metadata(book, with_changes(read_metadata(book), {"cover": str(img)}))
    again = save_and_reopen(book, tmp_path)
    assert again.data["OEBPS/Images/cover.png"] == PNG
    assert read_metadata(again).cover == "OEBPS/Images/cover.png"
    with zipfile.ZipFile(tmp_path / "out.epub") as zf:
        assert zf.testzip() is None


def test_parse_assignments():
    assert parse_assignments(["title=A = B", "Series-Index= 2 "]) == {"title": "A = B", "series_index": "2"}
    with pytest.raises(MetadataError, match="FIELD=VALUE"):
        parse_assignments(["title"])
    with pytest.raises(MetadataError, match="got 'colour=red'"):
        parse_assignments(["colour=red"])


def test_with_changes_does_not_touch_original(tmp_path):
    meta = read_metadata(EpubBook(make_meta_epub(tmp_path / "b.epub", 3)))
    new = with_changes(meta, {"authors": "", "tags": "a,b", "cover": ""})
    assert new.authors == [] and new.subjects == ["a", "b"] and new.new_cover is None
    assert meta.authors == ["Jane Doe"]


@pytest.mark.parametrize(
    "values, expected",
    [
        ({"title": "Ctrl\x01char\x0bs"}, ("title", "Ctrlchars")),
        ({"title": "Line\nbreak"}, ("title", "Line break")),
        ({"publisher": "\ud800 odd"}, ("publisher", "odd")),
        ({"description": "keep\nlines\x00"}, ("description", "keep\nlines")),
        ({"authors": " & & "}, ("authors", [])),
    ],
)
def test_pasted_control_characters_are_dropped(tmp_path, values, expected):
    book = EpubBook(make_meta_epub(tmp_path / "m.epub"))
    apply_metadata(book, with_changes(read_metadata(book), values))  # used to raise ValueError
    out = tmp_path / "o.epub"
    write_epub(book, out)
    key, value = expected
    assert getattr(read_metadata(EpubBook(out)), key) == value


@pytest.mark.parametrize(
    "values",
    [
        {"date": "2024-13-45"},
        {"date": "2023-02-30"},
        {"series_index": "-1"},
        {"series_index": "nan"},
        {"series_index": "1e400"},
    ],
)
def test_impossible_dates_and_numbers_are_refused(tmp_path, values):
    book = EpubBook(make_meta_epub(tmp_path / "m.epub"))
    with pytest.raises(MetadataError):
        apply_metadata(book, with_changes(read_metadata(book), values))


def test_kepubify_is_pointed_at_the_cover_image(tmp_path):
    from sift.epub.metadata import OPF, cover_item, point_at_cover_image

    book = EpubBook(make_meta_epub(tmp_path / "b.epub"))
    root = book.opf_doc().tree.getroot()
    item = cover_item(book)
    for meta in root.findall(f".//{OPF}meta"):
        if meta.get("name") == "cover":
            meta.getparent().remove(meta)
    item.set("properties", "cover-image")
    point_at_cover_image(book)
    names = {m.get("name"): m.get("content") for m in root.findall(f".//{OPF}meta")}
    assert names["cover"] == item.get("id") and book.opf_doc().dirty

    other = EpubBook(make_meta_epub(tmp_path / "c.epub", version=2, cover=False))  # red herring: no cover image, no tag
    point_at_cover_image(other)
    assert not [m for m in other.opf_doc().tree.getroot().findall(f".//{OPF}meta") if m.get("name") == "cover"]
