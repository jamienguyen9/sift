"""Data types for problems: Finding (from a checker), Issue (shown in the UI), IssueGroup."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING, NamedTuple, Optional

from sift.common.constants import V_BREAK
from sift.epub.book import EpubBook, Paragraph

if TYPE_CHECKING:
    from sift.checkers.base import Checker


class Op(StrEnum):
    """What applying a Finding does. A StrEnum, so saved scans and "replace" == Op.REPLACE still work."""

    REPLACE = "replace"  # change text[start:end] to the replacement (None: report only)
    RETITLE = "retitle"  # a replace on a heading, then its old title line (the next paragraph) goes
    FOOTNOTE = "footnote"  # cut text[start:end] (a translator's note) and add it as a footnote there
    MERGE_NEXT = "merge_next"  # join the paragraph with the next one
    REMOVE_BLOCK = "remove_block"  # delete the paragraph's block (only if xmlutil.removable allows it)
    STRIP_INVISIBLE = "strip_invisible"  # drop stray zero-width characters from the paragraph
    REMOVE_META = "remove_meta"  # delete a metadata element (package title, author...)
    REMOVE_DOC = "remove_doc"  # remove a whole chapter file (needs the book)
    CONVERT_QUOTES = "convert_quotes"  # book-wide: curl every straight quote (needs the book)
    NOTE = "note"  # information only, never applied


class Finding(NamedTuple):
    """One problem found by a checker, as offsets into Paragraph.text."""

    start: int
    end: int
    replacement: Optional[str]  # None => report only (for op 'replace')
    group: str
    message: str = ""
    op: str = Op.REPLACE  # an Op value; scan() rejects anything else
    default: Optional[bool] = None


TEXT_OPS = frozenset({Op.REPLACE, Op.RETITLE, Op.FOOTNOTE})  # ops whose edit is text[start:end] -> replacement


STRUCTURAL = frozenset(
    {Op.MERGE_NEXT, Op.REMOVE_BLOCK, Op.STRIP_INVISIBLE, Op.REMOVE_META, Op.REMOVE_DOC, Op.CONVERT_QUOTES}
)


@dataclass
class Issue:
    """A Finding plus its paragraph, ready to show in the UI and apply."""

    id: int
    checker: Checker
    para: Paragraph
    f: Finding
    original: str
    default: bool
    custom: Optional[str] = None  # user-typed replacement from the TUI
    covers: tuple[Issue, ...] = field(default=(), repr=False, compare=False)  # fixes this one includes

    @property
    def replacement(self) -> Optional[str]:
        """The user's typed fix if any, else the checker's suggestion."""
        return self.custom if self.custom is not None else self.f.replacement

    def snippet(self, width: int = 40) -> str:
        """The text around this issue on one line: '…all there [ was → ] was noise…'."""
        t, s, e = self.para.text, self.f.start, self.f.end
        if not t.strip():
            return "(empty paragraph)"
        if self.f.op == Op.MERGE_NEXT:
            rest = self.para.doc.paragraphs[self.para.index + 1].text[:width]
            return f"…{t[-width:]} [joins the next paragraph] {rest}…".replace(V_BREAK, " ")
        fix = self.replacement if self.f.op in TEXT_OPS else None
        change = self.original if fix is None else f"{self.original} → {fix}"
        text = ("…" if s > width else "") + t[max(0, s - width) : s] + f"[{change}]" + t[e : e + width]
        return (text + ("…" if e + width < len(t) else "")).replace(V_BREAK, " ")

    @property
    def fixable(self) -> bool:
        """True if applying this issue would change the book."""
        if self.f.op in STRUCTURAL:
            return True
        return self.f.op in TEXT_OPS and self.replacement is not None

    @property
    def ticked(self) -> bool:
        """True if this fix is picked unless you untick it (the review's start, --auto's choice)."""
        return self.default and self.fixable


@dataclass
class IssueGroup:
    """All issues with the same checker and key, e.g. every 'the the'."""

    checker: Checker
    key: str
    issues: list[Issue]
    ignored: bool = False
    _stats: Optional[str] = field(default=None, repr=False)

    def stats(self, book: EpubBook) -> str:
        """One-line summary: count and the chapters with the most (cached)."""
        if self._stats is None:
            self._stats = self._compute_stats(book)
        return self._stats

    def _compute_stats(self, book: EpubBook) -> str:
        """Build the summary text for stats()."""
        if all(i.f.op == Op.CONVERT_QUOTES for i in self.issues):
            return "the whole book"  # one choice, not one place (it sits on the first paragraph)
        per = Counter(i.para.doc.short for i in self.issues)
        n, total = len(self.issues), max(sum(d.in_spine for d in book.docs), 1)
        where = f"in {len(per)} of {total} chapters" if len(per) > 1 else f"in {next(iter(per))}"
        top = ", ".join(f"{d} ({c})" for d, c in per.most_common(3))
        return f"{n}× {where}" + (f" · most in {top}" if len(per) > 1 else "")
