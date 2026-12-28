"""File names Sift makes: book stems, formats, names that fit 255 bytes, scratch and unique names.
Pure path helpers with no library or book knowledge, so every layer can use them."""

from __future__ import annotations

import os
import re
import secrets
from pathlib import Path

TEMP_PREFIX = ".sift-"
OLD_DIR = "old"  # a library folder keeps originals and their change logs here
CHANGES_DIR = "changes"  # change logs of single written books
LOG_SUFFIX = ".changes.json"
NAME_MAX = 255  # bytes in one file name on nearly every file system (Linux, macOS, Windows, FAT)
ROOM = 20  # kept free in names we make, for " (2)", ".changes.json" and the like


def readable(name: str) -> str:
    """A file name a terminal can draw: bytes that aren't UTF-8 become \ufffd."""
    return name.encode("utf-8", "surrogateescape").decode("utf-8", "replace")


def book_stem(name: str) -> str:
    """'Book.kepub.epub' or 'Book.epub' -> 'Book'."""
    return re.sub(r"(?i)(\.kepub)?\.epub$", "", name)


def fit(stem: str, suffix: str, room: int = ROOM) -> str:
    """stem + suffix, with stem cut (between characters) so the name fits NAME_MAX bytes
    with room to spare. Long Chinese titles hit this: each character takes 3 bytes."""
    budget = NAME_MAX - room - len(suffix.encode("utf-8", "surrogateescape"))
    kept: list[str] = []
    used = 0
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
