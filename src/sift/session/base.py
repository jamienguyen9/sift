"""The types every session step shares."""

from __future__ import annotations

from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import TYPE_CHECKING, Callable, Literal, Optional

from sift.clean.issues import Issue, IssueGroup
from sift.clean.markup import MarkupFix
from sift.common.config import Config, default_ignore_file
from sift.common.filenames import side_file
from sift.epub.book import EpubBook
from sift.epub.metadata import BookMeta

if TYPE_CHECKING:
    import argparse

Choice = tuple[set[int], str, bool]  # (selected issue ids, "epub" or "kepub", repair markup)

Progress = Callable[[str, int, int], None]  # (what is happening, done, total)

Level = Literal["information", "warning", "error"]  # the same words as Textual's notify severities


class Cancelled(Exception):
    """Raised by a Progress callback to stop a job at a safe point (nothing half written)."""


def no_progress(stage: str, done: int, total: int) -> None:
    """A Progress that shows nothing."""


@dataclass(frozen=True)
class Report:
    """A message for the person and how serious it is: front ends choose colour or stream from level."""

    text: str
    level: Level = "information"

    @property
    def failed(self) -> bool:
        return self.level == "error"


@dataclass
class ScanOptions:
    """Scan options given for this run; None or False means "use your defaults".
    Field names match the command-line options (see from_args)."""

    lang: Optional[str] = None
    no_spelling: bool = False
    grammar: bool = False
    lt_remote: Optional[str] = None
    lt_public: bool = False
    lt_spelling: bool = False
    ignore_words: Optional[str] = None
    spell_freq_ignore: Optional[int] = None
    rules: Optional[str] = None
    no_rules: bool = False
    fixes: Optional[str] = None  # a proofreading fix list
    no_cache: bool = False
    update: Optional[str] = None  # a cleaned copy of this book: repeat its decisions (update_from)

    @classmethod
    def from_args(cls, a: argparse.Namespace) -> ScanOptions:
        """The scan options from parsed command-line arguments."""
        return cls(**{f.name: getattr(a, f.name) for f in fields(cls) if hasattr(a, f.name)})  # or the default

    @property
    def ignore_file(self) -> Path:
        """Where new ignored words are saved."""
        return Path(self.ignore_words) if self.ignore_words else default_ignore_file()


@dataclass
class Scanned:
    """A loaded and scanned book, ready for review."""

    book: EpubBook
    cfg: Config
    issues: list[Issue]
    sections: dict[str, list[IssueGroup]]
    markup: str
    cache_key: Optional[str] = None  # where this scan is saved (None = not saved)
    notes: list[Report] = field(default_factory=list)  # warnings and "used the saved scan"
    meta_edit: Optional[BookMeta] = None  # metadata changes made in the review screen
    send_copy: bool = False  # copy the result to a connected reader (or your send folder) and eject it
    stamp: tuple[int, int] = (0, 0)  # the file's size and change time when it was read
    markup_fixes: list[MarkupFix] = field(default_factory=list)  # what markup sums up
    replayed: set[int] = field(default_factory=set)  # picks repeated from the last clean (update_from)

    def ticked_ids(self) -> set[int]:
        """Ids of the fixes picked by default."""
        return {i.id for i in self.issues if i.ticked}

    def stats(self) -> str:
        """'24450 issues in 251 groups, 2338 documents, 5023973 words (language: en-US)'."""
        groups = sum(len(g) for g in self.sections.values())
        return (
            f"{len(self.issues)} issues in {groups} groups, {len(self.book.docs)} documents, "
            f"{self.book.word_count} words (language: {self.cfg.lang})"
        )


@dataclass
class ReviewResult:
    """What the review screen hands back: the choice (None = quit) plus what to remember."""

    choice: Optional[Choice]
    selected: set[int]
    new_ignores: set[str] = field(default_factory=set)
    meta_edit: Optional[BookMeta] = None
    send_copy: bool = False


@dataclass
class Outcome:
    """What was written."""

    applied: list[Issue]
    skipped: list[str]
    markup_fixes: list[MarkupFix]
    meta_changes: list[str]
    how: str  # 'epub writer', 'kepubify', 'built-in converter (kepubify failed: ...)'
    problem: str = ""  # why the preferred converter wasn't used (empty when all went to plan)
    seen: str = ""  # hashes of every paragraph decided on, for the next update (replay.seen_string)
    declined: str = ""  # hashes of the findings offered and not picked (replay.declined_string)


@dataclass
class BatchRequest:
    """Clean these books without the review screen, using the default fixes."""

    paths: list[Path]
    fmt: str  # "epub" or "kepub"
    repair: bool  # also repair page structure
    send_copy: bool  # copy the results to the reader (or your send folder), then eject it
    rename: bool  # rename the results with the saved pattern
    skip: list[str] = field(default_factory=list)  # leave these fixes out, like --skip


CHANGES_DIR = "changes"


def log_path(out: Path) -> Path:
    """Where one-file mode keeps out's change log: a changes/ folder beside it, not among the books."""
    return side_file(out.parent / CHANGES_DIR / out.name, ".changes.json")
