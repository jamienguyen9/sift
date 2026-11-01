"""Data types for problems: Finding (from a checker), Issue (shown in the UI), IssueGroup."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, NamedTuple, Optional

from sift.common.constants import V_BREAK
from sift.epub.book import EpubBook, Paragraph

if TYPE_CHECKING:
    from sift.checkers.base import Checker


class Finding(NamedTuple):
    """One problem found by a checker, as offsets into Paragraph.text."""

    start: int
    end: int
    replacement: Optional[str]  # None => report only (for op 'replace')
    group: str
    message: str = ""
    op: str = "replace"  # replace | merge_next | remove_block | strip_invisible | remove_meta | remove_doc |
    # convert_quotes (book-wide) | note
    default: Optional[bool] = None


STRUCTURAL = {"merge_next", "remove_block", "strip_invisible", "remove_meta", "remove_doc", "convert_quotes"}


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

    @property
    def replacement(self) -> Optional[str]:
        """The user's typed fix if any, else the checker's suggestion."""
        return self.custom if self.custom is not None else self.f.replacement

    def snippet(self, width: int = 40) -> str:
        """The text around this issue on one line: '…all there [ was → ] was noise…'."""
        t, s, e = self.para.text, self.f.start, self.f.end
        if not t.strip():
            return "(empty paragraph)"
        if self.f.op == "merge_next":
            rest = self.para.doc.paragraphs[self.para.index + 1].text[:width]
            return f"…{t[-width:]} [joins the next paragraph] {rest}…".replace(V_BREAK, " ")
        fix = self.replacement if self.f.op == "replace" else None
        change = self.original if fix is None else f"{self.original} → {fix}"
        text = ("…" if s > width else "") + t[max(0, s - width) : s] + f"[{change}]" + t[e : e + width]
        return (text + ("…" if e + width < len(t) else "")).replace(V_BREAK, " ")

    @property
    def fixable(self) -> bool:
        """True if applying this issue would change the book."""
        if self.f.op in STRUCTURAL:
            return True
        return self.f.op == "replace" and self.replacement is not None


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
        if all(i.f.op == "convert_quotes" for i in self.issues):
            return "the whole book"  # one choice, not one place (it sits on the first paragraph)
        per = Counter(i.para.doc.short for i in self.issues)
        n, total = len(self.issues), max(sum(d.in_spine for d in book.docs), 1)
        where = f"in {len(per)} of {total} chapters" if len(per) > 1 else f"in {next(iter(per))}"
        top = ", ".join(f"{d} ({c})" for d, c in per.most_common(3))
        return f"{n}× {where}" + (f" · most in {top}" if len(per) > 1 else "")
