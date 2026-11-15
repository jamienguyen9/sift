"""Library mode files: list a folder's EPUBs and swap in cleaned ones.
Originals move to old/; nothing is ever deleted or overwritten."""

from __future__ import annotations

import os
import re
import secrets
import shutil
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional, TypeVar

from sift.epub.metadata import BookMeta, is_placeholder_author, peek_metadata, series_label
from sift.files.locks import folder_lock

T = TypeVar("T")

OLD_DIR = "old"
TEMP_PREFIX = ".sift-"
NAME_MAX = 255  # bytes in one file name on nearly every file system (Linux, macOS, Windows, FAT)
ROOM = 20  # kept free in names we make, for " (2)", ".changes.json" and the like
SORTS = ["title", "author", "series", "modified", "file"]  # the order 'o' cycles through


@dataclass
class BookFile:
    """One EPUB in the library folder."""

    path: Path
    size: int
    modified: float
    cleaned: bool
    meta: Optional[BookMeta] = None  # None if the package file could not be read

    @property
    def title(self) -> str:
        return (self.meta.title if self.meta else "") or shown_name(self.path)

    @property
    def authors(self) -> str:
        return ", ".join(a for a in self.meta.authors if not is_placeholder_author(a)) if self.meta else ""

    @property
    def series(self) -> str:
        return series_label(self.meta) if self.meta else ""


def readable(name: str) -> str:
    """A file name a terminal can draw: bytes that aren't UTF-8 become \ufffd."""
    return name.encode("utf-8", "surrogateescape").decode("utf-8", "replace")


def book_stem(name: str) -> str:
    """'Book.kepub.epub' or 'Book.epub' -> 'Book'."""
    return re.sub(r"(?i)(\.kepub)?\.epub$", "", name)


def list_books(folder: Path) -> list[BookFile]:
    """EPUB files directly in folder (not in old/, not temp files), sorted by name.
    Raises OSError if the folder can't be read; files that vanish meanwhile are skipped."""
    old = folder / OLD_DIR
    try:
        archived = {book_stem(p.name).casefold() for p in old.iterdir() if p.is_file()} if old.is_dir() else set()
    except OSError:
        archived = set()
    books = []
    for p in folder.iterdir():
        if p.suffix.lower() != ".epub" or p.name.startswith("."):
            continue
        try:
            if not p.is_file():
                continue
            st = p.stat()
        except OSError:
            continue  # deleted or unreadable since the folder was listed
        cleaned = book_stem(p.name).casefold() in archived
        books.append(BookFile(p, st.st_size, st.st_mtime, cleaned, peek_metadata(p)))
    return sorted(books, key=lambda b: b.path.name.casefold())


def _number(text: str) -> float:
    try:
        return float(text)
    except ValueError:
        return float("inf")


def fold(text: str) -> str:
    """Lower case without accents, for searching and sorting: 'Éclair' -> 'eclair', 'İstanbul' -> 'istanbul'.
    Only accents on Latin, Greek and Cyrillic letters go; marks other scripts need are kept."""
    out, base = [], ""
    for ch in unicodedata.normalize("NFKD", text):
        if unicodedata.combining(ch):
            if base < "֐":
                continue
        else:
            base = ch
        out.append(ch)
    return unicodedata.normalize("NFC", "".join(out).casefold())


ARTICLE = re.compile(r"^(?:the|an?)\s+(?=\S)")
DIGITS = re.compile(r"(\d+)")


def _natural(text: str) -> list:
    """Sort key where numbers count as numbers: 'Book 2' before 'Book 10'."""
    parts = DIGITS.split(fold(text))
    return [int(p) if k % 2 else p for k, p in enumerate(parts)]


def title_key(title: str) -> list:
    """Title sort key: ignores accents, case and a leading 'The', 'A' or 'An'."""
    return _natural(ARTICLE.sub("", fold(title).lstrip()))


def sort_books(books: list[BookFile], by: str) -> list[BookFile]:
    """Sort by title, author, series (then number), modified (newest first) or file name."""
    name = lambda b: _natural(b.path.name)  # noqa: E731
    if by == "title":
        return sorted(books, key=lambda b: (title_key(b.title), name(b)))
    if by == "author":
        return sorted(books, key=lambda b: (not b.authors, fold(b.authors), title_key(b.title)))
    if by == "series":
        return sorted(
            books,
            key=lambda b: (
                not (b.meta and b.meta.series),
                title_key(b.meta.series if b.meta else ""),
                _number(b.meta.series_index if b.meta else ""),
                title_key(b.title),
            ),
        )
    if by == "modified":
        return sorted(books, key=lambda b: -b.modified)
    return sorted(books, key=name)


def matches(book: BookFile, query: str) -> bool:
    """True if every word of query appears in the title, authors, series or file name.
    Accents and case don't matter: 'eclair' finds 'Éclair'."""
    hay = fold(" ".join((book.title, book.authors, book.series, readable(book.path.name))))
    return all(word in hay for word in fold(query).split())


def fit(stem: str, suffix: str, room: int = ROOM) -> str:
    """stem + suffix, with stem cut (between characters) so the name fits NAME_MAX bytes
    with room to spare. Long Chinese titles hit this: each character takes 3 bytes."""
    budget = NAME_MAX - room - len(suffix.encode("utf-8", "surrogateescape"))
    kept, used = [], 0
    for ch in stem:
        used += len(ch.encode("utf-8", "surrogateescape"))
        if used > budget:
            stem = "".join(kept).rstrip(" .") or "book"
            break
        kept.append(ch)
    return stem + suffix


def side_file(path: Path, suffix: str) -> Path:
    """A file named after path, like 'Book.epub.changes.json', shortened if needed."""
    return path.with_name(fit(path.name, suffix, room=0))


def scratch(folder: Path, ext: str = ".tmp") -> Path:
    """A short, unused hidden name in folder for writing a file before renaming it into place
    (short so it works however long the book's own name is)."""
    while (candidate := folder / f"{TEMP_PREFIX}{secrets.token_hex(6)}{ext}").exists():
        pass
    return candidate


def same_file(a: Path, b: Path) -> bool:
    """True if a and b are one file: 'Book.epub' and 'book.epub' are on macOS and Windows, not on Linux."""
    try:
        return os.path.samefile(a, b)
    except OSError:  # one of them doesn't exist
        return False


def unique_path(path: Path) -> Path:
    """path, or 'name (2).epub', 'name (3).epub'... if it already exists."""
    if not path.exists():
        return path
    stem, ext = book_stem(path.name), path.name[len(book_stem(path.name)) :]
    n = 2
    while (candidate := path.with_name(fit(stem, f" ({n}){ext}", room=0))).exists():
        n += 1
    return candidate


def final_name(src: Path, fmt: str) -> str:
    """Name of the cleaned file: same name as the original, .kepub.epub for KEPUB.
    Shortened (leaving ROOM) only when it doesn't fit: a .kepub.epub made from a 250-byte name."""
    stem, suffix = book_stem(src.name), ".kepub.epub" if fmt == "kepub" else ".epub"
    name = stem + suffix
    return name if len(name.encode("utf-8", "surrogateescape")) <= NAME_MAX else fit(stem, suffix)


def temp_output(src: Path) -> Path:
    """Hidden file next to src to write the cleaned book into first."""
    return scratch(src.parent, ".epub")


def swap_in(src: Path, cleaned: Path, fmt: str) -> tuple[Path, Path, Optional[Path]]:
    """Move src into old/ and the cleaned file into its place. Returns (final, archived, displaced):
    displaced is another file that had the final name (now in old/ too). On failure the files are moved back."""
    if not src.is_file():  # deleted while it was being reviewed
        raise FileNotFoundError(f"{shown_name(src)} is no longer there")
    old = src.parent / OLD_DIR
    old.mkdir(exist_ok=True)
    archived = unique_path(old / src.name)
    final = src.parent / final_name(src, fmt)
    if book_stem(final.name) != book_stem(src.name):  # shortened: a file there is another book, not a copy
        final = unique_path(final)
    displaced = None
    shutil.move(str(src), str(archived))
    try:
        if final.exists():  # e.g. a KEPUB made earlier from this book
            displaced = unique_path(old / final.name)
            shutil.move(str(final), str(displaced))
        cleaned.replace(final)
    except OSError:
        if displaced is not None and displaced.exists() and not final.exists():
            shutil.move(str(displaced), str(final))
        shutil.move(str(archived), str(src))
        raise
    return final, archived, displaced


def replace_with_many(
    src: Path, names: list[str], write: Callable[[list[Path]], T], expect: Optional[tuple[int, int]] = None
) -> tuple[list[Path], Path, T]:
    """Write several files made from src (e.g. volumes) via write(temp paths), then move src
    to old/. Clashes become 'name (2).epub'; on failure nothing changes.
    Returns (new files, archived original, write's result)."""
    temps = [scratch(src.parent, ".epub") for _ in names]
    try:
        result = write(temps)
        with folder_lock(src.parent):  # names are checked and taken in one turn
            _check_unchanged(src, expect)
            old = src.parent / OLD_DIR
            old.mkdir(exist_ok=True)
            archived = unique_path(old / src.name)
            shutil.move(str(src), str(archived))
            finals: list[Path] = []
            try:
                for tmp, name in zip(temps, names):
                    final = unique_path(src.parent / name)
                    tmp.replace(final)
                    finals.append(final)
            except OSError:
                for f in finals:  # only files we just made
                    f.unlink(missing_ok=True)
                shutil.move(str(archived), str(src))
                raise
        return finals, archived, result
    finally:
        for t in temps:
            t.unlink(missing_ok=True)


def fmt_of(path: Path) -> str:
    """'kepub' for .kepub.epub files, else 'epub'."""
    return "kepub" if path.name.lower().endswith(".kepub.epub") else "epub"


def shown_name(path: Path) -> str:
    """How the app names a book: 'Book' for Book.epub and Book.kepub.epub.
    Kobo only opens KEPUBs named .kepub.epub, so the file keeps it and the app hides it."""
    return readable(book_stem(path.name))


def with_format(path: Path) -> str:
    """'Book · KEPUB' or 'Book · EPUB'."""
    return f"{shown_name(path)} \u00b7 {fmt_of(path).upper()}"


class BookChanged(OSError):
    """The book changed on disk after it was read (another program or Sift window saved it)."""


def file_stamp(path: Path) -> tuple[int, int]:
    """Size and change time, to notice a book that changed on disk after it was read."""
    try:
        st = path.stat()
    except OSError:
        return (0, 0)
    return (st.st_size, st.st_mtime_ns)


def _check_unchanged(src: Path, expect: Optional[tuple[int, int]]) -> None:
    if expect is not None and expect != (0, 0) and file_stamp(src) != expect:
        raise BookChanged(f"{shown_name(src)} changed on disk after it was opened; open it again")


def write_in_place(
    src: Path, fmt: str, write: Callable[[Path], T], expect: Optional[tuple[int, int]] = None
) -> tuple[Path, Path, Optional[Path], T]:
    """Write a new version of src with write(temp path), then swap it in (expect: the file_stamp
    src had when read). Returns (final, archived, displaced, write's result); failures change nothing."""
    tmp = temp_output(src)
    try:
        result = write(tmp)
        with folder_lock(src.parent):  # another Sift window may be saving here too
            _check_unchanged(src, expect)
            final, archived, displaced = swap_in(src, tmp, fmt)
        return final, archived, displaced, result
    finally:
        tmp.unlink(missing_ok=True)
