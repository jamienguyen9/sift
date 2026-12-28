"""The one-book app: scan the book with a progress bar, then the review screen."""

from __future__ import annotations

from pathlib import Path
from typing import Optional, Union

from sift.clean.issues import IssueGroup
from sift.common.config import Config
from sift.common.filenames import shown_name
from sift.epub.book import EpubBook
from sift.session import Cancelled, ReviewResult, Scanned, ScanOptions, scan_book
from sift.tui.base import SiftApp
from sift.tui.progress import Failed, WorkScreen
from sift.tui.review import IssueTree, ReviewScreen  # noqa: F401 (IssueTree used by tests)
from sift.tui.theme import setup_theme

# What FixerApp exits with: (the scan, the review) or an error message
Result = Union[tuple[Scanned, Optional[ReviewResult]], str]


class FixerApp(SiftApp[Result]):
    """Review one book. Give it a scanned book, or a path and options to scan it here first."""

    def __init__(
        self,
        book: Optional[EpubBook] = None,
        sections: Optional[dict[str, list[IssueGroup]]] = None,
        markup: str = "",
        *,
        scanned: Optional[Scanned] = None,
        src: Optional[Path] = None,
        options: Optional[ScanOptions] = None,
        output: Optional[str] = None,  # -o
    ) -> None:
        super().__init__()
        if scanned is None and book is not None:
            sections = sections or {}
            issues = [i for gs in sections.values() for g in gs for i in g.issues]
            scanned = Scanned(book, Config(), issues, sections, markup)
        self.scanned, self.src, self.options = scanned, src, options or ScanOptions()
        where = f"goes to {output}" if output else "is a new file next to the original"
        self.saves_to = f"The cleaned copy {where}. Your original is not changed."
        self.review: Optional[ReviewScreen] = None

    def on_mount(self) -> None:
        for problem in setup_theme(self):
            self.notify(problem, severity="warning", timeout=10)
        if self.scanned is not None:
            self._review(self.scanned)
            return
        src = self.src
        if src is None:
            raise ValueError("FixerApp needs a scanned book or a book file")
        self.title = f"Sift · {shown_name(src)}"
        job = WorkScreen(
            f"Opening {shown_name(src)}", lambda progress: scan_book(src, self.options, progress), can_stop=True
        )
        self.push_screen(job, self._scanned)

    def _scanned(self, result: Optional[Scanned | Failed]) -> None:
        if result is None:  # Textual's type allows it; a WorkScreen always closes with a value
            return  # pragma: no cover
        if isinstance(result, Failed) and isinstance(result.error, Cancelled):
            self.exit(None)  # stopped with Esc: nothing changed
            return
        if isinstance(result, Failed):
            self.exit(f"Could not open {self.src.name if self.src else 'the book'}: {result.error}")
            return
        self.scanned = result
        if not result.issues and not result.markup and not result.replayed:
            self.exit((result, None))
            return
        self._review(result)

    def _review(self, s: Scanned) -> None:
        self.review = ReviewScreen(s, self.saves_to)
        for note in s.notes:
            self.notify(note.text, severity=note.level, timeout=8)
        self.push_screen(self.review, lambda r: self.exit((s, r)))

    # The review's state, for tests and callers

    @property
    def selected(self) -> set[int]:
        return self.review.selected if self.review else set()

    @property
    def new_ignores(self) -> set[str]:
        return self.review.new_ignores if self.review else set()

    @property
    def meta_edit(self):
        return self.review.meta_edit if self.review else None

    @property
    def send_copy(self) -> bool:
        return self.review.send_copy if self.review else False
