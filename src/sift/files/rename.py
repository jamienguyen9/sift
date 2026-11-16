"""Rename book files from metadata with a pattern like "{author} - {series} {index} - {title}".
Empty fields are left out tidily: a " - " part with only empty fields is dropped, and so is
[bracketed text] with any empty field, as in "{title}[ by {author}]"."""

from __future__ import annotations

import re
import shutil
from pathlib import Path
from typing import Optional

from sift.common.filenames import book_stem, fit, same_file, unique_path
from sift.epub.metadata import AUTHOR_SEP, BookMeta, clean_title, is_placeholder_author, peek_metadata
from sift.files.library import OLD_DIR
from sift.files.locks import folder_lock

FIELDS = ("title", "author", "authors", "series", "index", "year")
EXAMPLE = "{author} - {series} {index} - {title}"
FIELD_RX = re.compile(r"\{(\w+)\}")
OPTIONAL_RX = re.compile(r"\[([^\[\]]*)\]")  # "[ by {author}]"
MAX_STEM = 150  # leave room for the folder path on Windows


class RenameError(ValueError):
    """A bad pattern, with a message for the user."""


def _index(text: str) -> str:
    """'3' -> '03', '2.5' -> '02.5' so files sort in order; other text unchanged."""
    m = re.fullmatch(r"(\d+)(\.\d+)?", text.strip())
    return f"{int(m.group(1)):02d}{m.group(2) or ''}" if m else text.strip()


def field_values(meta: BookMeta) -> dict[str, str]:
    """The values a pattern can use."""
    authors = [a for a in meta.authors if not is_placeholder_author(a)]
    return {
        "title": clean_title(meta.title),  # no website names in file names, even before cleaning
        "author": authors[0] if authors else "",
        "authors": AUTHOR_SEP.join(authors),
        "series": meta.series.strip(),
        "index": _index(meta.series_index) if meta.series.strip() else "",
        "year": meta.date.strip()[:4] if re.match(r"\d{4}", meta.date.strip()) else "",
    }


def check_pattern(pattern: str) -> None:
    """Raise RenameError if the pattern can't produce a name."""
    used = FIELD_RX.findall(pattern)
    unknown = sorted(set(used) - set(FIELDS))
    if unknown:
        raise RenameError(f"Unknown field {{{unknown[0]}}}. Use: " + " ".join(f"{{{f}}}" for f in FIELDS))
    if "title" not in used:
        raise RenameError("The pattern needs {title}, or books could end up with the same name.")


def safe_name(text: str) -> str:
    """Make text usable as a file name on Windows, macOS and Linux (and on a Kobo)."""
    text = re.sub(r"\s*:\s+", " - ", text)  # "Title: Sub" -> "Title - Sub", "Re:Zero" -> "Re-Zero"
    text = text.replace(":", "-").replace("/", "-").replace("\\", "-")
    text = re.sub(r'[*?"<>|\x00-\x1f]', "", text)
    text = re.sub(r"\s+", " ", text).strip(" .")
    return fit(text[:MAX_STEM].rstrip(" ."), "", room=55).rstrip(" .")  # 200 bytes: CJK is 3 per character


def format_stem(pattern: str, meta: BookMeta) -> str:
    """The new file name (without extension) for a book, or '' if the title is missing."""
    check_pattern(pattern)
    values = field_values(meta)
    if not values["title"]:
        return ""
    pattern = OPTIONAL_RX.sub(
        lambda m: m.group(1) if all(values[f] for f in FIELD_RX.findall(m.group(1))) else "", pattern
    )
    parts = []
    for part in pattern.split(" - "):
        fields = FIELD_RX.findall(part)
        if fields and not any(values[f] for f in fields):
            continue  # e.g. "{series} {index}" for a book without a series
        parts.append(re.sub(r"\s+", " ", FIELD_RX.sub(lambda m: values[m.group(1)], part)).strip())
    return safe_name(" - ".join(p for p in parts if p))


def new_name(path: Path, pattern: str) -> Optional[str]:
    """What path would be renamed to (None if unreadable, no title, or already named so)."""
    meta = peek_metadata(path)
    stem = format_stem(pattern, meta) if meta else ""
    if not stem:
        return None
    name = stem + path.name[len(book_stem(path.name)) :]
    return None if name == path.name else name


def _move(src: Path, dest: Path) -> Path:
    """Rename src to dest, never over another file (a clash becomes 'name (2).epub').
    Only src itself may sit at dest: a change of case on macOS and Windows."""
    if not same_file(src, dest):
        dest = unique_path(dest)
    shutil.move(str(src), str(dest))
    return dest


def rename_book(path: Path, pattern: str) -> Optional[Path]:
    """Rename one book by the pattern. Returns the new path, or None if nothing changed.
    Its original in old/ (and change log) is renamed too, so they stay paired."""
    with folder_lock(path.parent):  # another Sift window may be naming files here too
        return _rename(path, pattern)


def _rename(path: Path, pattern: str) -> Optional[Path]:
    name = new_name(path, pattern)
    if name is None:
        return None
    old_stem = book_stem(path.name)
    final = _move(path, path.with_name(name))
    old_dir = path.parent / OLD_DIR
    for f in sorted(old_dir.iterdir()) if old_dir.is_dir() else []:
        head, rest = f.name[: len(old_stem)], f.name[len(old_stem) :]  # rest: ".epub", ".epub.changes.json"...
        if f.is_file() and head.casefold() == old_stem.casefold() and rest.lower().startswith((".epub", ".kepub")):
            _move(f, f.with_name(book_stem(final.name) + rest))
    return final
