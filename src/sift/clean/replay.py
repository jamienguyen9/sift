"""Clean a newer download of a book the way the last one was cleaned: findings in paragraphs seen
before take the old decisions from its change log; only findings in new text are left to review."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Optional

from sift.clean.issues import TEXT_OPS, Issue
from sift.common.errors import EpubError
from sift.epub.book import EpubBook, Paragraph

LISTED = frozenset({"proofread", "proofread_unsure"})  # fix list entries: the list may have been corrected since
HASH_LEN = 12  # hex characters of each paragraph's hash in a log's "seen" string


def para_hash(text: str) -> str:
    """A short fingerprint of a paragraph's text (as scanned, before any fix)."""
    return hashlib.blake2b(text.encode("utf-8", "surrogatepass"), digest_size=HASH_LEN // 2).hexdigest()


def seen_string(paras: Iterable[Paragraph]) -> str:
    """Every paragraph the user was shown, as one string of hashes (compact in JSON)."""
    return "".join(sorted({para_hash(p.text) for p in paras}))


def finding_hash(i: Issue) -> str:
    """A finding as it was offered (the checker's own fix, not a typed one), wherever its paragraph is."""
    return para_hash(f"{para_hash(i.para.text)}|{i.checker.id}|{i.f.op}|{i.original}|{i.f.replacement}")


def declined_string(issues: Iterable[Issue]) -> str:
    """The findings offered and not picked, as one string of hashes."""
    return "".join(sorted({finding_hash(i) for i in issues}))


def _split(s: str) -> set[str]:
    return {s[k : k + HASH_LEN] for k in range(0, len(s), HASH_LEN)}


def all_paragraphs(book: EpubBook) -> Iterable[Paragraph]:
    """Body and meta paragraphs (titles, contents labels) of every file."""
    for doc in book.docs:
        yield from doc.paragraphs


@dataclass
class Decisions:
    """What the last clean decided: the paragraphs it saw, and the changes it made in each."""

    seen: set[str] = field(default_factory=set)
    declined: Optional[set[str]] = None  # findings offered and not picked (None: an older log, all of them)
    exact: set[tuple] = field(default_factory=set)  # (para hash, check, op, from, to)
    typed: dict[tuple, Optional[str]] = field(default_factory=dict)  # (para hash, check, op, from) -> what was written
    retyped: dict[tuple, str] = field(default_factory=dict)  # (para hash, from) -> your own text over a listed fix

    def add(self, para: str, entry: dict) -> None:
        """Take in one applied change from a log."""
        check, op, old, new = (entry.get(k) for k in ("check", "op", "from", "to"))
        self.exact.add((para, check, op, old, new))
        self.typed.setdefault((para, check, op, old), new)
        if check in LISTED and "offered" in entry and isinstance(new, str):
            self.retyped.setdefault((para, old), new)


def load_decisions(log: Path, lang: str) -> Decisions:
    """Read a change log. A log from before paragraph hashes is read with the original it sits
    beside (library mode keeps both in old/). Raises EpubError if it can't be used."""
    try:
        data = json.loads(log.read_text("utf-8"))
        applied = data["applied"]
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise EpubError(f"cannot read the change log {log.name}: {e}") from e
    d = Decisions()
    if isinstance(data.get("seen"), str):
        d.seen = _split(data["seen"])
        d.declined = _split(data["declined"]) if isinstance(data.get("declined"), str) else None
        for entry in applied:
            if entry.get("para"):
                d.add(entry["para"], entry)
        return d
    original = log.with_name(log.name.removesuffix(".changes.json"))
    if not original.is_file():
        raise EpubError(f"{log.name} is from an older Sift and the book it was made from isn't beside it")
    old = EpubBook(original)
    old.load(lang)
    d.seen = {para_hash(p.text) for p in all_paragraphs(old)}
    docs = {doc.href: doc for doc in old.docs}
    for entry in applied:
        doc, k = docs.get(entry.get("doc")), entry.get("paragraph")
        if doc is not None and isinstance(k, int) and 0 < k <= len(doc.paragraphs):
            d.add(para_hash(doc.paragraphs[k - 1].text), entry)
    return d


def replay(issues: list[Issue], d: Decisions) -> tuple[set[int], list[Issue]]:
    """Decide the findings in paragraphs seen before as last time (a typed fix is typed again).
    Returns (ids chosen that way, the findings to review: in new text, or new since the last clean)."""
    chosen: set[int] = set()
    new: list[Issue] = []
    for i in issues:
        h = para_hash(i.para.text)
        if h not in d.seen:
            new.append(i)
            continue
        op, rep = str(i.f.op), i.replacement
        if (h, i.checker.id, op, i.original, rep) in d.exact:
            chosen.add(i.id)
        elif i.checker.id in LISTED:  # today's list wins, except over what you left out or typed yourself
            if d.declined is None or finding_hash(i) not in d.declined:
                if i.f.op not in TEXT_OPS or (h, i.original) not in d.retyped:
                    new.append(i)
                    continue
                i.custom = d.retyped[(h, i.original)]
                chosen.add(i.id)
        elif i.f.op in TEXT_OPS and (h, i.checker.id, op, i.original) in d.typed:
            i.custom = d.typed[(h, i.checker.id, op, i.original)]
            chosen.add(i.id)
        elif d.declined is not None and finding_hash(i) not in d.declined:
            new.append(i)  # not offered last time (a check added or improved since): yours to decide
            continue
        i.default = i.id in chosen  # --auto and the review screen start from these
    return chosen, new
