"""Library mode file handling and the saved folder setting."""

from __future__ import annotations

from pathlib import Path

import pytest

from sift.common.filenames import book_stem, unique_path
from sift.files.library import final_name, list_books, swap_in, temp_output
from sift.files.settings import forget_library, get_library, set_library, settings_file


def touch(path: Path, data: bytes = b"x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def test_settings_remember_and_forget(tmp_path):
    assert get_library() is None
    lib = tmp_path / "Books"
    lib.mkdir()
    assert set_library(lib) == (lib.resolve(), None)  # (saved folder, no problem)
    assert get_library() == lib.resolve()
    assert forget_library() is None
    assert get_library() is None


def test_settings_ignore_missing_folder_and_bad_file(tmp_path):
    lib = tmp_path / "Gone"
    lib.mkdir()
    set_library(lib)
    lib.rmdir()
    assert get_library() is None  # folder deleted since last run: ask again
    settings_file().write_text("{not json", "utf-8")
    assert get_library() is None


def test_list_books_skips_old_temp_and_other_files(tmp_path):
    touch(tmp_path / "b.epub")
    touch(tmp_path / "A.kepub.epub")
    touch(tmp_path / "notes.txt")
    touch(tmp_path / ".sift-b.epub")  # half-written output
    touch(tmp_path / "old" / "c.epub")
    touch(tmp_path / "c.epub")
    books = list_books(tmp_path)
    assert [b.path.name for b in books] == ["A.kepub.epub", "b.epub", "c.epub"]
    assert [b.cleaned for b in books] == [False, False, True]  # c has an original in old/


@pytest.mark.parametrize(
    "name,fmt,expected",
    [
        ("Book.epub", "epub", "Book.epub"),
        ("Book.epub", "kepub", "Book.kepub.epub"),
        ("Book.kepub.epub", "epub", "Book.epub"),
        ("Book.EPUB", "kepub", "Book.kepub.epub"),
    ],
)
def test_final_name(name, fmt, expected):
    assert final_name(Path(name), fmt) == expected
    assert book_stem(expected) == "Book"


def test_unique_path(tmp_path):
    touch(tmp_path / "Book.kepub.epub")
    touch(tmp_path / "Book (2).kepub.epub")
    assert unique_path(tmp_path / "Book.kepub.epub").name == "Book (3).kepub.epub"
    assert unique_path(tmp_path / "New.epub").name == "New.epub"


def test_swap_in_epub(tmp_path):
    src = touch(tmp_path / "Book.epub", b"original")
    cleaned = touch(temp_output(src), b"cleaned")
    final, archived, displaced = swap_in(src, cleaned, "epub")
    assert displaced is None and final == tmp_path / "Book.epub" and final.read_bytes() == b"cleaned"
    assert archived == tmp_path / "old" / "Book.epub" and archived.read_bytes() == b"original"
    assert not cleaned.exists()


def test_swap_in_never_overwrites(tmp_path):
    touch(tmp_path / "old" / "Book.epub", b"first original")
    touch(tmp_path / "Book.kepub.epub", b"older kepub")
    src = touch(tmp_path / "Book.epub", b"second original")
    final, archived, displaced = swap_in(src, touch(temp_output(src), b"new kepub"), "kepub")
    assert displaced == tmp_path / "old" / "Book.kepub.epub"
    assert final.name == "Book.kepub.epub" and final.read_bytes() == b"new kepub"
    assert archived.name == "Book (2).epub" and archived.read_bytes() == b"second original"
    assert (tmp_path / "old" / "Book.kepub.epub").read_bytes() == b"older kepub"  # moved, not deleted
    assert (tmp_path / "old" / "Book.epub").read_bytes() == b"first original"


def test_swap_in_rolls_back_on_failure(tmp_path, monkeypatch):
    src = touch(tmp_path / "Book.epub", b"original")
    cleaned = touch(temp_output(src), b"cleaned")

    def boom(self, target):
        raise OSError("disk full")

    monkeypatch.setattr(Path, "replace", boom)
    with pytest.raises(OSError):
        swap_in(src, cleaned, "epub")
    assert src.read_bytes() == b"original"  # back where it was
    assert not (tmp_path / "old" / "Book.epub").exists()


def shelf(*specs):
    """BookFiles from (title, author, series, number) without touching the disk."""
    from sift.epub.metadata import BookMeta
    from sift.files.library import BookFile

    return [
        BookFile(
            Path(f"/lib/{t}.epub"), 1, k, False, BookMeta(title=t, authors=[a] if a else [], series=s, series_index=n)
        )
        for k, (t, a, s, n) in enumerate(specs)
    ]


def titles(books):
    return [b.title for b in books]


def test_search_ignores_accents_and_case():
    from sift.files.library import matches

    eclair, istanbul, nobody = shelf(
        ("Éclair", "Renée", "", ""), ("İstanbul Nights", "", "", ""), ("Plain", "", "", "")
    )
    assert matches(eclair, "eclair") and matches(eclair, "ECLAIR renee") and matches(eclair, "éclair")
    assert matches(istanbul, "istanbul nights") and not matches(nobody, "eclair")


def test_sort_ignores_accents_articles_and_counts_numbers():
    from sift.files.library import sort_books

    books = shelf(
        ("Zeta", "", "", ""),
        ("Éclair", "", "", ""),
        ("The Beginning", "", "", ""),
        ("Book 10", "", "", ""),
        ("Book 2", "", "", ""),
        ("A", "", "", ""),  # a title that is only an article keeps it
        ("alpha", "", "", ""),
    )
    assert titles(sort_books(books, "title")) == ["A", "alpha", "The Beginning", "Book 2", "Book 10", "Éclair", "Zeta"]


def test_series_sort_ignores_the_and_accents():
    from sift.files.library import sort_books

    books = shelf(
        ("Two", "", "The Expanse", "2"), ("Loose", "", "", ""), ("One", "", "Expanse", "1"), ("É", "", "Étoile", "1")
    )
    assert titles(sort_books(books, "series")) == ["É", "One", "Two", "Loose"]


def test_fold_keeps_marks_other_scripts_need():
    from sift.files.library import fold

    assert fold("किताब") == "किताब"  # Hindi vowel signs stay
    assert fold("が") == "が"  # Japanese ga is not ka
    assert fold("Straße") == "strasse" and fold("Việt") == "viet"
