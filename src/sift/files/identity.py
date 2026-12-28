"""What makes two files the same book. book_key finds a copy under another name (title, authors and
series place must all agree); different_books guards a file already at the same name (only details
both files have can disagree)."""

from __future__ import annotations

import unicodedata
from typing import Optional

from sift.epub.metadata import BookMeta, clean_title, is_placeholder_author

PLACEHOLDER_TITLES = {"", "untitled", "unknown", "no title", "book"}  # these say nothing about which book it is


def fold(text: str) -> str:
    """Lower case without accents, for searching and sorting: 'Éclair' -> 'eclair', 'İstanbul' -> 'istanbul'.
    Only accents on Latin, Greek and Cyrillic letters go; marks other scripts need are kept."""
    out, base = [], ""
    for ch in unicodedata.normalize("NFKD", text):
        if unicodedata.combining(ch):
            if base < "\u0590":
                continue
        else:
            base = ch
        out.append(ch)
    return unicodedata.normalize("NFC", "".join(out).casefold())


def book_key(meta: Optional[BookMeta]) -> Optional[tuple]:
    """(title, authors, series, number) of a book, or None if they don't say enough to tell.
    Titles are compared cleaned: 'Story | Site' and the 'Story' Sift made of it are one book."""
    title = fold(clean_title(meta.title).strip()) if meta else ""
    if meta is None or title in PLACEHOLDER_TITLES:
        return None
    authors = [fold(a.strip()) for a in meta.authors if not is_placeholder_author(a)]
    if not authors:
        return None
    return title, tuple(sorted(authors)), fold(meta.series.strip()), meta.series_index.strip()


def _facts(meta: BookMeta) -> tuple[str, tuple[str, ...], str, str]:
    """(title, real authors, series, series number) to compare, '' or () where unknown."""
    title = fold(clean_title(meta.title).strip())
    authors = tuple(sorted(fold(a.strip()) for a in meta.authors if not is_placeholder_author(a)))
    series = fold(meta.series.strip())
    try:
        number = f"{float(meta.series_index):g}" if series else ""  # '1' and '1.0' are the same place
    except ValueError:
        number = meta.series_index.strip() if series else ""
    return ("" if title in PLACEHOLDER_TITLES else title), authors, series, number


def different_books(a: Optional[BookMeta], b: Optional[BookMeta]) -> bool:
    """True if two files' metadata disagree on title, authors or series place. Details missing on
    either side never count, so a same-named file without metadata is still taken as the same book."""
    if a is None or b is None:
        return False
    return any(x and y and x != y for x, y in zip(_facts(a), _facts(b)))
