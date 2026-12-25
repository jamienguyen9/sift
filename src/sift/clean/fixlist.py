"""Proofreading fix lists: an ID for each paragraph (printed by sift text) and reading a JSON Lines list."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Iterator

from sift.clean.replay import para_hash
from sift.common.errors import EpubError
from sift.epub.book import EpubBook, Paragraph

ID_RX = re.compile(r"([0-9]{1,9}):([0-9a-f]{12})")
KIND_LEN = 40


@dataclass(frozen=True)
class Entry:
    """One line of a fix list."""

    line: int
    number: int
    hash: str
    op: str  # "replace", "join" or "remove"
    kind: str
    sure: bool
    find: str
    replace: str


@dataclass
class FixList:
    entries: list[Entry]
    problems: list[str]  # "line N: why"
    digest: str  # of the file: part of the saved-scan key


def numbered(book: EpubBook) -> Iterator[tuple[str, Paragraph, str]]:
    """(ID, paragraph, shown text) for every body paragraph that isn't blank."""
    n = 0
    for para in book.paragraphs():
        shown = " ".join(para.visible[0].split())
        if shown:
            n += 1
            yield f"{n}:{para_hash(para.text)}", para, shown


def _entry(line: int, text: str) -> Entry:
    """The entry on one line; ValueError says what is wrong with it."""
    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        raise ValueError("not JSON") from None
    if not isinstance(data, dict):
        raise ValueError("not an object")
    ident = data.get("id")
    m = ID_RX.fullmatch(ident) if isinstance(ident, str) else None
    if not m:
        raise ValueError("bad id")
    kind, find, new = data.get("kind") or "fix", data.get("find"), data.get("replace")
    if not isinstance(kind, str):
        raise ValueError("kind is not text")
    if kind in ("join", "remove") and find in (None, ""):
        op, find, new = kind, "", ""
    elif not isinstance(find, str) or not find or not isinstance(new, str):
        raise ValueError("needs find and replace")
    else:
        op = "replace"
    try:
        "".join((kind, find, new)).encode()
    except UnicodeEncodeError:
        raise ValueError("not valid text") from None
    return Entry(line, int(m[1]), m[2], op, kind[:KIND_LEN], data.get("sure") is True, find, new)


def load_fixes(path: Path) -> FixList:
    """Read a fix list. A bad line is a problem in the result; an unreadable file raises EpubError."""
    try:
        raw = path.read_bytes()
        text = raw.decode("utf-8-sig")
    except (OSError, UnicodeDecodeError) as e:
        raise EpubError(f"Could not read the fix list {path.name}: {e}") from e
    entries: dict[Entry, Entry] = {}  # without its line number -> first one
    problems: list[str] = []
    for n, line in enumerate(text.split("\n"), 1):  # not splitlines: JSON text may hold U+2028
        if not line.strip():
            continue
        try:
            entry = _entry(n, line)
        except ValueError as e:
            problems.append(f"line {n}: {e}")
            continue
        entries.setdefault(replace(entry, line=0), entry)
    return FixList(list(entries.values()), problems, hashlib.blake2b(raw, digest_size=16).hexdigest())
