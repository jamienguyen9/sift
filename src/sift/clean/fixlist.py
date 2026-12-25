"""Proofreading fix lists: paragraph IDs (sift text), reading a JSON Lines list, and matching it to a book."""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Iterator

from sift.clean.issues import Finding, Op
from sift.clean.replay import para_hash
from sift.common.constants import V_BREAK, V_OBJECT
from sift.common.errors import EpubError
from sift.common.textutil import NOT_XML, span_back
from sift.epub.book import EpubBook, Paragraph
from sift.epub.xmlutil import has_id, has_nested_blocks, join_target, removable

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


def _unprintable(c: str) -> bool:
    """A control, private-use or surrogate character, one XML can't hold, or the one that stands for an image."""
    return c == V_OBJECT or bool(NOT_XML.match(c)) or unicodedata.category(c) in ("Cc", "Co", "Cs")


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
    if any(map(_unprintable, new)):  # deleting them instead would join words
        raise ValueError("replace holds a control or other unprintable character")
    kind = "".join(c for c in kind if not _unprintable(c))[:KIND_LEN] or "fix"  # untrusted, shown as a label
    return Entry(line, int(m[1]), m[2], op, kind, data.get("sure") is True, find, new)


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


def _positions(visible: str) -> list[int]:
    """Where each character of the shown text (whitespace runs collapsed) sits in visible."""
    at: list[int] = []
    end = 0
    for m in re.finditer(r"\S+", visible):
        if at:
            at.append(end)  # the one space standing for the gap
        at.extend(range(m.start(), m.end()))
        end = m.end()
    return at


def _changed(find: str, new: str) -> tuple[int, int, str]:
    """(offset in find, length, new text) from the first to the last differing word; each side keeps one."""
    a, b = find.split(" "), new.split(" ")
    most = min(len(a), len(b)) - 1
    i = j = 0
    while i < most and a[i] == b[i]:
        i += 1
    while i + j < most and a[-1 - j] == b[-1 - j]:
        j += 1
    lead = len(" ".join(a[:i])) + 1 if i else 0
    return lead, len(" ".join(a[i : len(a) - j])), " ".join(b[i : len(b) - j])


def _text_fix(entry: Entry, para: Paragraph, shown: str) -> Finding | str:
    """The finding for a find/replace entry, or why there is none."""
    at = shown.find(entry.find)
    if at < 0:
        return "text not found in the paragraph"
    if shown.find(entry.find, at + 1) >= 0:
        return "text occurs more than once in the paragraph"
    if entry.find == entry.replace:
        return "replace is the same as find"
    lead, length, new = _changed(entry.find, entry.replace)
    s, e = at + lead, at + lead + length
    visible, keep = para.visible
    where = _positions(visible)
    start = where[s] if s < len(where) else where[-1] + 1
    if e <= s:
        end = start
    else:  # a span ending on a collapsed space takes the whole gap
        end = where[e] if shown[e - 1] == " " else where[e - 1] + 1
    start, end = span_back(keep, start, end, len(para.text))
    if para.touches_virtual(start, end):
        return "text runs across a line break or image"
    old = para.text[start:end]
    msg = f"Proofreading: “{old}” → “{new}”"
    return Finding(start, end, new, entry.kind, msg, default=entry.sure)


def _holds_more(para: Paragraph) -> bool:
    """True if the paragraph is more than one line of text: <br>-separated lines or an image."""
    cuts = [-1, *sorted(k for k in para.virtual if para.text[k] == V_BREAK), len(para.text)]
    lines = sum(bool(para.text[a + 1 : b].strip()) for a, b in zip(cuts, cuts[1:]))
    return lines > 1 or any(para.text[k] == V_OBJECT for k in para.virtual)


def _finding(entry: Entry, para: Paragraph, shown: str) -> Finding | str:
    """What one entry does to its paragraph, or why it can't."""
    if entry.op == "replace":
        return _text_fix(entry, para, shown)
    end = len(para.text)
    if entry.op == "join":
        after = para.doc.paragraphs[para.index + 1 : para.index + 2]
        has_text = after and not after[0].meta and after[0].visible[0].replace(V_OBJECT, "").strip()
        fits = has_text and join_target(para.block) is after[0].block
        op = Op.MERGE_NEXT if fits else Op.NOTE
        why = "the next block is not a <p> right after it" if has_text else "there is no text to join it with"
        msg = "Proofreading: join with the next paragraph" + ("" if fits else f" by hand ({why})")
        return Finding(end, end, None, entry.kind, msg, op=op, default=entry.sure)
    alone = sum(p.block is para.block for p in para.doc.paragraphs) == 1
    more = not alone or has_nested_blocks(para.block) or _holds_more(para)
    op = Op.REMOVE_BLOCK if removable(para.block) and not more else Op.NOTE
    msg = "Proofreading: remove this paragraph"
    if op == Op.NOTE:
        whys = ["it holds more than this line"] * more + ["it may be a link target"] * has_id(para.block)
        msg += f" by hand ({' and '.join(whys) or 'its text sits straight in the page'})"
    return Finding(0, end, None, entry.kind, msg, op=op, default=entry.sure)


def resolve(book: EpubBook, fixes: FixList) -> tuple[dict[tuple[str, int], list[tuple[Entry, Finding]]], list[str]]:
    """Match each entry to its paragraph: (findings by (doc href, paragraph index), problems)."""
    by_number: dict[int, tuple[str, Paragraph, str]] = {}
    by_hash: dict[str, list[tuple[Paragraph, str]]] = {}
    for ident, para, shown in numbered(book):
        number, digest = ident.split(":")
        by_number[int(number)] = digest, para, shown
        by_hash.setdefault(digest, []).append((para, shown))
    found: dict[tuple[str, int], list[tuple[Entry, Finding]]] = {}
    problems = list(fixes.problems)
    for entry in fixes.entries:
        here = by_number.get(entry.number)
        if here and here[0] == entry.hash:
            match = [here[1:]]
        else:
            match = by_hash.get(entry.hash, [])
        if len(match) != 1:
            problems.append(f"line {entry.line}: no paragraph with that id")
            continue
        para, shown = match[0]
        result = _finding(entry, para, shown)
        if isinstance(result, str):
            problems.append(f"line {entry.line}: {result}")
        else:
            found.setdefault((para.doc.href, para.index), []).append((entry, result))
    return found, problems
