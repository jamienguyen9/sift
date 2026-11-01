"""Renaming books from their metadata."""

from __future__ import annotations

import pytest

from samples import make_meta_epub
from sift.epub.book import EpubBook
from sift.epub.metadata import BookMeta, apply_metadata, read_metadata, with_changes
from sift.epub.writer import write_epub
from sift.files.rename import RenameError, check_pattern, format_stem, new_name, rename_book, safe_name

PATTERN = "{author} - {series} {index} - {title}"


def meta(**kw) -> BookMeta:
    return BookMeta(**{"title": "Long Road", "authors": ["Ann Lee"], **kw})


@pytest.mark.parametrize(
    "m, pattern, stem",
    [
        (meta(series="Saga", series_index="3"), PATTERN, "Ann Lee - Saga 03 - Long Road"),
        (meta(series="Saga", series_index="2.5"), PATTERN, "Ann Lee - Saga 02.5 - Long Road"),
        (meta(), PATTERN, "Ann Lee - Long Road"),  # no series: that part is left out
        (meta(authors=["<unknown>"]), PATTERN, "Long Road"),  # placeholder author ignored
        (meta(title="Long Road Novel Chapters | Light Novel World"), "{title}", "Long Road"),  # site name dropped
        (meta(title="Why? A/B: Test*"), "{title}", "Why A-B - Test"),  # unsafe characters
        (meta(date="2021-12-18"), "{title} ({year})", "Long Road (2021)"),
        (meta(authors=["A", "B"]), "{authors} - {title}", "A & B - Long Road"),
        (meta(title=""), PATTERN, ""),  # no title: no new name
        (meta(authors=[]), "{title}[ by {author}]", "Long Road"),  # [optional] part dropped
        (meta(), "{title}[ by {author}]", "Long Road by Ann Lee"),
    ],
)
def test_format_stem(m, pattern, stem):
    assert format_stem(pattern, m) == stem


def test_pattern_errors():
    with pytest.raises(RenameError, match="Unknown field"):
        check_pattern("{author} - {name}")
    with pytest.raises(RenameError, match="needs"):
        check_pattern("{author}")
    assert safe_name("  .x. ") == "x" and len(safe_name("y" * 400)) == 150


def write_book(path, **values):
    book = EpubBook(make_meta_epub(path.parent / ("src-" + path.name)))
    apply_metadata(book, with_changes(read_metadata(book), values))
    write_epub(book, path)
    return path


def test_rename_book_keeps_old_partner(tmp_path):
    book = write_book(tmp_path / "x.kepub.epub", title="Long Road", authors="Ann Lee", series="")
    (tmp_path / "old").mkdir()
    (tmp_path / "old" / "x.epub").write_text("original")
    (tmp_path / "old" / "x.epub.changes.json").write_text("{}")
    (tmp_path / "old" / "x2.epub").write_text("another book")
    new = rename_book(book, PATTERN)
    assert new == tmp_path / "Ann Lee - Long Road.kepub.epub" and new.exists() and not book.exists()
    names = sorted(p.name for p in (tmp_path / "old").iterdir())
    assert names == ["Ann Lee - Long Road.epub", "Ann Lee - Long Road.epub.changes.json", "x2.epub"]
    assert rename_book(new, PATTERN) is None  # already named so
    assert new_name(new, "{title}") == "Long Road.kepub.epub"


def test_rename_never_overwrites(tmp_path):
    taken = tmp_path / "Long Road.epub"
    taken.write_text("someone else's book")
    book = write_book(tmp_path / "a.epub", title="Long Road")
    assert rename_book(book, "{title}") == tmp_path / "Long Road (2).epub"
    assert taken.read_text() == "someone else's book"
