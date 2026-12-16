"""Library mode files: list a folder's EPUBs and swap in cleaned ones.
Originals move to old/; nothing is ever deleted or overwritten."""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import re
import secrets
import shutil
import unicodedata
import zlib
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Callable, Optional, TypeVar

from sift.common.filenames import NAME_MAX, book_stem, fit, readable, scratch, shown_name, unique_path
from sift.epub.metadata import BookMeta, is_placeholder_author, peek_metadata, series_label
from sift.files.locks import folder_lock, state_dir

T = TypeVar("T")

OLD_DIR = "old"
SORTS = ["title", "author", "series", "modified", "file"]  # the order 'o' cycles through
LISTINGS_KEPT = 30  # folders whose book metadata is remembered between runs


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


def list_books(folder: Path) -> list[BookFile]:
    """EPUB files directly in folder (not in old/, not temp files), sorted by name.
    Raises OSError if the folder can't be read; files that vanish meanwhile are skipped."""
    old = folder / OLD_DIR
    try:
        archived = {book_stem(p.name).casefold() for p in old.iterdir() if p.is_file()} if old.is_dir() else set()
    except OSError:
        archived = set()
    books = []
    saved = _load_listing(folder)
    rows: dict[str, list] = {}
    for p in folder.iterdir():
        if p.suffix.lower() != ".epub" or p.name.startswith("."):
            continue
        try:
            if not p.is_file():
                continue
            st = p.stat()
        except OSError:
            continue  # deleted or unreadable since the folder was listed
        found, meta = _saved_meta(saved.get(p.name), st)
        if not found:
            meta = peek_metadata(p)
        rows[p.name] = [st.st_mtime_ns, st.st_size, _meta_fields(meta)]
        cleaned = book_stem(p.name).casefold() in archived
        books.append(BookFile(p, st.st_size, st.st_mtime, cleaned, meta))
    if rows != saved:
        _save_listing(folder, rows)
    return sorted(books, key=lambda b: b.path.name.casefold())


# Book metadata remembered between runs: opening every book's ZIP took about 4 ms per book on each start.
_SAVED_FIELDS = [f.name for f in fields(BookMeta) if f.name not in ("new_cover", "cover_data")]


def _listing_file(folder: Path) -> Path:
    """~/.cache/sift/library/<hash of the folder>.json.gz"""
    return state_dir("library") / f"{hashlib.sha256(os.fsencode(folder.resolve())).hexdigest()[:32]}.json.gz"


def _meta_fields(meta: Optional[BookMeta]) -> Optional[dict]:
    return None if meta is None else {k: getattr(meta, k) for k in _SAVED_FIELDS}


def _saved_meta(row: object, st: os.stat_result) -> tuple[bool, Optional[BookMeta]]:
    """(True, metadata or None if unreadable) when row was saved for this very file version, else (False, None)."""
    if not (isinstance(row, list) and len(row) == 3 and row[:2] == [st.st_mtime_ns, st.st_size]):
        return False, None
    data = row[2]
    if data is None:
        return True, None
    defaults = BookMeta()
    if not (isinstance(data, dict) and set(data) == set(_SAVED_FIELDS)) or any(
        type(data[k]) is not type(getattr(defaults, k)) for k in _SAVED_FIELDS
    ):
        return False, None  # damaged or from another version: read the book again
    if any(not all(isinstance(v, str) for v in data[k]) for k in _SAVED_FIELDS if isinstance(data[k], list)):
        return False, None
    return True, BookMeta(**data)


def _load_listing(folder: Path) -> dict:
    """The saved rows for folder: {file name: [mtime_ns, size, fields or None]} (empty if none or damaged)."""
    try:
        with gzip.open(_listing_file(folder), "rt", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError, EOFError, zlib.error):
        return {}
    return data if isinstance(data, dict) else {}


def _save_listing(folder: Path, rows: dict) -> None:
    """Save rows atomically and keep the newest LISTINGS_KEPT folders. Best effort: never stops a listing."""
    try:
        target = _listing_file(folder)
    except OSError:
        return
    tmp = target.with_name(f".{target.name}-{secrets.token_hex(4)}.tmp")  # its own: two windows may save
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with gzip.open(tmp, "wt", encoding="utf-8") as fh:
            json.dump(rows, fh)  # ASCII escapes: undecodable file names survive the round trip
        tmp.replace(target)
        for old in sorted(target.parent.glob("*.json.gz"), key=_mtime, reverse=True)[LISTINGS_KEPT:]:
            old.unlink(missing_ok=True)
    except (OSError, ValueError):
        pass
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass


def _mtime(p: Path) -> float:
    try:
        return p.stat().st_mtime
    except OSError:
        return 0.0  # deleted meanwhile (another Sift window)


def _number(text: str) -> float:
    try:
        return float(text)
    except ValueError:
        return float("inf")


PLACEHOLDER_TITLES = {"", "untitled", "unknown", "no title", "book"}  # these say nothing about which book it is


def book_key(meta: Optional[BookMeta]) -> Optional[tuple]:
    """What makes two files the same book, or None if they don't say enough to tell."""
    if meta is None or fold(meta.title.strip()) in PLACEHOLDER_TITLES:
        return None
    authors = [fold(a.strip()) for a in meta.authors if not is_placeholder_author(a)]
    if not authors:
        return None
    return fold(meta.title.strip()), tuple(sorted(authors)), fold(meta.series.strip()), meta.series_index.strip()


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


def replace_many_with_one(
    srcs: list[Path], name: str, write: Callable[[Path], T], expects: list[tuple[int, int]]
) -> tuple[Path, list[Path], T]:
    """Write one file made from srcs (a joined book) via write(temp path), then move every src to old/
    (expects: their file_stamps when read). On failure nothing changes. Returns (new file, archived, result)."""
    folder = srcs[0].parent
    tmp = scratch(folder, ".epub")
    try:
        result = write(tmp)
        with folder_lock(folder):  # names are checked and taken in one turn
            for src, expect in zip(srcs, expects):  # no stamps given: nothing to compare
                _check_unchanged(src, expect)
            moved: list[tuple[Path, Path]] = []
            try:
                for src in srcs:
                    old = src.parent / OLD_DIR
                    old.mkdir(exist_ok=True)
                    archived = unique_path(old / src.name)
                    shutil.move(str(src), str(archived))
                    moved.append((src, archived))
                final = unique_path(folder / name)
                tmp.replace(final)
            except OSError:
                for src, archived in reversed(moved):
                    shutil.move(str(archived), str(src))
                raise
        return final, [a for _, a in moved], result
    finally:
        tmp.unlink(missing_ok=True)


def _same_device(a: Path, b: Path) -> bool:
    return a.stat().st_dev == b.stat().st_dev


def move_to(src: Path, folder: Path, name: Optional[str] = None) -> Path:
    """Move src into folder under a name nothing there has yet (its own, or name). Returns where it went.
    Across drives it copies to a temp name first: a failed copy never leaves half a book."""
    folder.mkdir(parents=True, exist_ok=True)
    with folder_lock(folder):
        dest = unique_path(folder / (name or src.name))
        if _same_device(src, folder):
            shutil.move(str(src), str(dest))
            return dest
        tmp = scratch(folder, ".part")
        try:
            shutil.copy2(src, tmp)
            tmp.replace(dest)
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
        src.unlink()
    return dest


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
