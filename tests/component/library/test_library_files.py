"""Library mode file handling and the saved folder setting."""

from __future__ import annotations

import gzip
import json
from pathlib import Path

import pytest

from sift.common.filenames import book_stem, unique_path
from sift.epub.book import EpubBook
from sift.epub.metadata import apply_metadata, read_metadata, with_changes
from sift.epub.writer import write_epub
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
    touch(tmp_path / "old" / "c.epub.changes.json", b'{"applied": []}')
    touch(tmp_path / "old" / "b.epub")  # an original without a log: nothing says b was cleaned
    touch(tmp_path / "c.epub")
    books = list_books(tmp_path)
    assert [b.path.name for b in books] == ["A.kepub.epub", "b.epub", "c.epub"]
    assert [b.cleaned for b in books] == [False, False, True]  # only c has a log of a clean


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


def test_book_metadata_is_remembered_between_runs(tmp_path, monkeypatch):
    from samples import make_meta_epub
    from sift.epub import metadata
    from sift.files import library

    lib = tmp_path / "Books"
    lib.mkdir()
    a = make_meta_epub(lib / "a.epub")
    make_meta_epub(lib / "b.epub", version=2)
    first = {b.path.name: (b.title, b.authors, b.series) for b in list_books(lib)}
    metadata._PEEK_CACHE.clear()  # a new run: only the saved listing is left
    monkeypatch.setattr(library, "peek_metadata", lambda p: pytest.fail(f"opened {p.name} again"))
    assert {b.path.name: (b.title, b.authors, b.series) for b in list_books(lib)} == first

    book = EpubBook(a)  # a changed book is read again
    apply_metadata(book, with_changes(read_metadata(book), {"title": "Renamed"}))
    write_epub(book, tmp_path / "new.epub")
    (tmp_path / "new.epub").replace(a)
    monkeypatch.setattr(library, "peek_metadata", metadata.peek_metadata)
    assert {b.path.name: b.title for b in list_books(lib)}["a.epub"] == "Renamed"


def test_damaged_saved_listing_is_ignored(tmp_path):
    from samples import make_meta_epub
    from sift.files import library

    lib = tmp_path / "Books"
    lib.mkdir()
    make_meta_epub(lib / "a.epub")
    title = list_books(lib)[0].title
    saved = library._listing_file(lib)
    for junk in (b"not gzip", gzip.compress(b'{"a.epub": [1, 2, {"title": 5}]}'), gzip.compress(b"[]")):
        saved.write_bytes(junk)
        assert list_books(lib)[0].title == title
    st = (lib / "a.epub").stat()
    wrong = {"a.epub": [st.st_mtime_ns, st.st_size, {"title": ["not", "text"]}]}
    saved.write_bytes(gzip.compress(json.dumps(wrong).encode()))
    assert list_books(lib)[0].title == title  # this very file version, but not text: read again


def test_replace_many_with_one_moves_the_parts_to_old(tmp_path):
    from sift.files.library import replace_many_with_one

    a, b = tmp_path / "a.epub", tmp_path / "b.epub"
    a.write_bytes(b"A")
    b.write_bytes(b"B")
    final, archived, result = replace_many_with_one(
        [a, b], "Joined.epub", lambda out: (out.write_bytes(b"AB"), 7)[1], []
    )
    assert (final.name, final.read_bytes(), result) == ("Joined.epub", b"AB", 7)
    assert [p.read_bytes() for p in archived] == [b"A", b"B"] and all(p.parent.name == "old" for p in archived)
    assert sorted(p.name for p in tmp_path.iterdir() if p.name != "cache") == ["Joined.epub", "old"]


def test_replace_many_with_one_puts_everything_back_on_failure(tmp_path, monkeypatch):
    from pathlib import Path

    from sift.files.library import replace_many_with_one

    a, b = tmp_path / "a.epub", tmp_path / "b.epub"
    a.write_bytes(b"A")
    b.write_bytes(b"B")

    def broken(self, target):
        raise OSError("disk full")

    monkeypatch.setattr(Path, "replace", broken)  # the joined book can't be moved into place
    with pytest.raises(OSError):
        replace_many_with_one([a, b], "Joined.epub", lambda out: out.write_bytes(b"AB"), [])
    monkeypatch.undo()
    assert (a.read_bytes(), b.read_bytes()) == (b"A", b"B")
    assert not (tmp_path / "Joined.epub").exists()
    assert sorted(p.name for p in tmp_path.glob("*.epub")) == ["a.epub", "b.epub"]


def test_move_to_another_drive_never_leaves_half_a_file(tmp_path, monkeypatch):
    import shutil as sh

    from sift.files import library

    src, folder = tmp_path / "dl" / "story.epub", tmp_path / "lib"
    src.parent.mkdir()
    folder.mkdir()
    src.write_bytes(b"x" * 1000)
    monkeypatch.setattr(library, "_same_device", lambda a, b: False)

    def half(a, b, **kw):
        Path(b).write_bytes(b"x" * 10)
        raise OSError("disk full")

    monkeypatch.setattr(sh, "copy2", half)
    with pytest.raises(OSError):
        library.move_to(src, folder)
    assert list(folder.iterdir()) == [] and src.read_bytes() == b"x" * 1000
    monkeypatch.undo()
    monkeypatch.setattr(library, "_same_device", lambda a, b: False)
    dest = library.move_to(src, folder)
    assert dest == folder / "story.epub" and dest.read_bytes() == b"x" * 1000 and not src.exists()
