"""The steps every front end shares: scan, review picks, apply and write, metadata, split, sending, batch.
Nothing here prints or draws: progress goes to a callback and results come back as Reports."""

from __future__ import annotations

import itertools
import json
import re
import shutil
import zipfile
from dataclasses import dataclass, field, fields, replace
from pathlib import Path
from typing import TYPE_CHECKING, Callable, Iterator, Literal, Optional

from sift.clean.apply import apply_fixes
from sift.clean.cache import load_scan, save_choices, save_scan, scan_key
from sift.clean.issues import Issue, IssueGroup, Op
from sift.clean.markup import MarkupFix, markup_summary, repair_markup
from sift.clean.replay import all_paragraphs, declined_string, load_decisions, para_hash, replay, seen_string
from sift.clean.rules import load_rules
from sift.clean.scan import group_issues, scan
from sift.clean.spell import SpellBackend
from sift.common.config import Config, default_ignore_file, legacy_ignore_file, read_words
from sift.common.errors import EpubError
from sift.common.filenames import book_stem, fit, fmt_of, shown_name, side_file, with_format
from sift.common.textutil import normalize_lang, plural
from sift.device.reader import KOBO, Reader, eject, find_reader, find_target, kept_reason, send
from sift.epub.book import HEADINGS, EpubBook
from sift.epub.join import JoinError, JoinPlan, build_joined
from sift.epub.kepub import make_kepub
from sift.epub.metadata import BookMeta, MetadataError, apply_metadata, peek_metadata, read_metadata
from sift.epub.split import Contents, SplitError, Volume, volume_names, write_volumes
from sift.epub.writer import write_epub
from sift.epub.xmlutil import local
from sift.files.library import (
    OLD_DIR,
    BookFile,
    book_key,
    file_stamp,
    fold,
    move_to,
    replace_many_with_one,
    replace_with_many,
    write_in_place,
)
from sift.files.locks import folder_lock
from sift.files.rename import RenameError, rename_book, safe_name
from sift.files.settings import Defaults, get_library, load_defaults

if TYPE_CHECKING:
    import argparse

Choice = tuple[set[int], str, bool]  # (selected issue ids, "epub" or "kepub", repair markup)
Progress = Callable[[str, int, int], None]  # (what is happening, done, total)
Level = Literal["information", "warning", "error"]  # the same words as Textual's notify severities
CHECKING = "Checking (the first part takes a while on big books)"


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


# Scanning


def scan_book(
    src: Path, opts: ScanOptions, progress: Progress = no_progress, defaults: Optional[Defaults] = None
) -> Scanned:
    """Load and scan a book. Raises EpubError for unusable files.
    Options given for the run win, else your defaults; a saved scan is reused."""
    d = defaults or load_defaults()
    stamp = file_stamp(src)
    book = EpubBook(src)
    cfg = Config(
        lang=normalize_lang(opts.lang or d.lang or "") or book.language or "en-US",
        spelling=d.spelling and not opts.no_spelling,
        grammar=opts.grammar or opts.lt_public or bool(opts.lt_remote),
        lt_remote=opts.lt_remote,
        lt_public=opts.lt_public,
        lt_spelling=opts.lt_spelling,
        spell_freq_ignore=d.spell_freq_ignore if opts.spell_freq_ignore is None else opts.spell_freq_ignore,
        ignore=read_words(default_ignore_file()) | read_words(legacy_ignore_file()) | read_words(opts.ignore_file),
    )
    if not opts.no_rules:
        cfg.rules, problems = load_rules(Path(opts.rules).expanduser() if opts.rules else None)
        cfg.warnings.extend(problems)  # a broken rule is skipped and reported, never fatal
    progress("Loading dictionaries", 0, 1)
    cfg.spell = SpellBackend.create(cfg) if cfg.spelling else None
    key = scan_key(src, cfg) if d.cache and not opts.no_cache else None
    total, done = len(book.spine), 0

    def read_tick() -> None:
        nonlocal done
        done += 1
        progress(f"Reading {shown_name(src)}", done, total)

    book.load(cfg.base_lang, read_tick)
    notes: list[Report] = []
    issues = load_scan(key, book, cfg) if key else None
    if issues is None:
        checked, n_docs = 0, len(book.docs)
        progress(CHECKING, 0, n_docs)

        def check_tick() -> None:
            nonlocal checked
            checked += 1
            progress(CHECKING, checked, n_docs)

        issues = scan(book, cfg, check_tick)
        if key:
            save_scan(key, issues, cfg.warnings)
    else:
        notes.append(Report("Used the saved scan of this book (--no-cache to scan again)."))
    progress("Checking page structure", 0, 1)
    fixes = repair_markup(book, apply=False)
    warnings = [Report(f"warning: {w}", "warning") for w in dict.fromkeys(cfg.warnings + book.errors)]
    s = Scanned(
        book,
        cfg,
        issues,
        group_issues(issues),
        markup_summary(fixes),
        key,
        warnings + notes,
        stamp=stamp,
        markup_fixes=fixes,
    )
    if opts.update:
        progress("Repeating the last clean", 0, 1)
        report = update_from(s, Path(opts.update).expanduser())
        if report.level == "error":
            raise EpubError(report.text)
        s.notes.append(report)
    return s


def cleaned(log: Path) -> bool:
    """A change log from a clean (a metadata edit or a split writes one without "applied")."""
    try:
        return isinstance(json.loads(log.read_text("utf-8")).get("applied"), list)
    except (OSError, ValueError, AttributeError):
        return False


def find_log(previous: Path) -> Optional[Path]:
    """The newest change log of a clean of this book: changes/ beside it (one-file mode), old/ beside it
    (library mode, named after the original), or the .changes.json itself."""
    if previous.name.endswith(".changes.json"):
        return previous if previous.is_file() else None
    stem = book_stem(previous.name)
    names = re.compile(re.escape(stem) + r"(?:\.fixed)?(?: \(\d+\))?")  # 'Book.fixed', 'Book (2)'
    found = [side_file(previous, ".changes.json"), log_path(previous)]
    for folder in (previous.parent / CHANGES_DIR, previous.parent / OLD_DIR):
        if folder.is_dir():
            found += [f for f in folder.glob("*.changes.json") if names.fullmatch(book_stem(f.name[:-13]))]
    logs = sorted({f for f in found if f.is_file()}, key=lambda f: f.stat().st_mtime, reverse=True)
    return next((f for f in logs if cleaned(f)), None)  # a later title edit's log has no decisions


def update_from(s: Scanned, previous: Path) -> Report:
    """Make s a newer download of the cleaned book previous: repeat its decisions (and keep its
    metadata) for text seen before, and leave only findings in new text to review."""
    log = find_log(previous)
    if log is None:
        return Report(f"No change log found for {shown_name(previous)}: was it cleaned with Sift?", "error")
    try:
        decisions = load_decisions(log, s.cfg.base_lang)
        if not previous.name.endswith(".changes.json"):
            cleaned = EpubBook(previous)
            s.meta_edit = read_metadata(cleaned)  # titles, authors and the cover you set by hand
            s.meta_edit.cover_data = cleaned.data.get(s.meta_edit.cover) if s.meta_edit.cover else None
    except (EpubError, MetadataError) as e:
        return Report(f"Cannot update from {shown_name(previous)}: {e}", "error")
    story = {para_hash(p.text) for p in s.book.paragraphs() if local(p.block.tag) not in HEADINGS}
    if not decisions.seen & story:  # story text: every web novel has a 'Chapter 1' heading
        s.meta_edit = None
        return Report(f"{shown_name(previous)} shares no text with this book: is it the same story?", "error")
    s.replayed, new = replay(s.issues, decisions)
    s.sections = group_issues(new)
    return Report(
        f"Repeated {plural(len(s.replayed), 'fix', 'fixes')} from the last clean ({log.name}); "
        f"{plural(len(new), 'finding')} in new or changed text to review."
    )


def skipped_ids(issues: list[Issue], patterns: list[str]) -> tuple[set[int], list[str]]:
    """Issues named by --skip ('repeat' or 'repeat:was was', part of the group). Returns (ids, unused patterns)."""
    ids: set[int] = set()
    unused = []
    for pattern in patterns:
        check, _, group = pattern.partition(":")
        hits = {i.id for i in issues if i.checker.id == check and group.casefold() in i.f.group.casefold()}
        ids |= hits
        if not hits:
            unused.append(pattern)
    return ids, unused


def auto_choice(s: Scanned, fmt: str, repair: bool, skip: list[str]) -> tuple[Optional[Choice], list[str]]:
    """What an unattended clean applies: the default fixes minus skip. Returns (the choice, or None
    if there is nothing to do; skip patterns that matched nothing)."""
    skipped, unused = skipped_ids(s.issues, skip)
    s.replayed -= skipped  # skip beats the last clean's picks too
    ids = s.ticked_ids() - skipped
    if not ids and not (s.markup and repair):
        return None, unused
    return (ids, fmt, repair), unused


def pending_markup(s: Scanned, chosen: set[int]) -> str:
    """The page-structure summary for these picks: problems inside a paragraph or chapter that a
    chosen fix removes don't count (2,334 footers with align="center" go anyway)."""
    if not s.markup_fixes:
        return s.markup
    gone = {id(i.para.block) for i in s.issues if i.id in chosen and i.f.op == Op.REMOVE_BLOCK}
    gone_docs = {i.para.doc.href for i in s.issues if i.id in chosen and i.f.op == Op.REMOVE_DOC}

    def left(f: MarkupFix) -> bool:
        if f.doc in gone_docs:
            return False
        return f.el is None or not any(id(e) in gone for e in itertools.chain([f.el], f.el.iterancestors()))

    return markup_summary([f for f in s.markup_fixes if left(f)])


# After the review


def save_review(s: Scanned, r: ReviewResult, opts: ScanOptions) -> list[Report]:
    """Remember the picks, save newly ignored words, keep metadata edits."""
    if s.cache_key:
        save_choices(s.cache_key, s.issues, r.selected)  # reopening the book restores these picks
    s.meta_edit, s.send_copy = r.meta_edit, r.send_copy
    if not r.new_ignores:
        return []
    path = opts.ignore_file
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        old = path.read_bytes() if path.is_file() else b""
        with path.open("a", encoding="utf-8") as fh:  # a hand-edited list may lack its last line break
            fh.write(
                ("\n" if old and not old.endswith(b"\n") else "") + "".join(f"{w}\n" for w in sorted(r.new_ignores))
            )
    except OSError as e:
        return [Report(f"warning: could not save ignore list: {e}", "warning")]
    return [Report(f"Added {plural(len(r.new_ignores), 'word')} to {path}")]


# Writing


def apply_and_write(s: Scanned, choice: Choice, out: Path) -> Outcome:
    """Apply the chosen fixes and write the book to out (EPUB or KEPUB)."""
    chosen_ids, fmt, repair = choice
    chosen_ids = chosen_ids | s.replayed
    seen = seen_string(all_paragraphs(s.book))  # before fixing: the texts the next download is compared with
    declined = declined_string(i for i in s.issues if i.id not in chosen_ids)
    applied, skipped = apply_fixes((i for i in s.issues if i.id in chosen_ids), s.book)
    markup_fixes = repair_markup(s.book, apply=True) if repair else []
    meta_changes = apply_metadata(s.book, s.meta_edit) if s.meta_edit else []
    if fmt == "kepub":
        made = make_kepub(s.book, out)
        return Outcome(applied, skipped, markup_fixes, meta_changes, str(made), made.problem, seen, declined)
    write_epub(s.book, out)
    return Outcome(applied, skipped, markup_fixes, meta_changes, "epub writer", seen=seen, declined=declined)


def backup(out: Path) -> Optional[Path]:
    """Copy an existing out to out.bak (or out.2.bak...) before it is replaced. Returns the copy."""
    if not out.exists():
        return None
    bak, n = side_file(out, ".bak"), 2
    while bak.exists():
        bak, n = side_file(out, f".{n}.bak"), n + 1
    shutil.copy2(out, bak)
    return bak


CHANGES_DIR = "changes"


def log_path(out: Path) -> Path:
    """Where one-file mode keeps out's change log: a changes/ folder beside it, not among the books."""
    return side_file(out.parent / CHANGES_DIR / out.name, ".changes.json")


def write_change_log(path: Path, data: dict) -> Optional[str]:
    """Save a change log as JSON. Returns a warning if that failed (the book itself is already written)."""
    try:
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=1), "utf-8")
    except OSError as e:
        return f"warning: could not save the change log {path.name}: {e}"
    return None


def write_log(path: Path, outcome: Outcome) -> Optional[str]:
    """Save the applied changes as JSON. Returns a warning if that failed."""
    log = [
        {
            "doc": i.para.doc.href,
            "paragraph": i.para.index + 1,
            "check": i.checker.id,
            "group": i.f.group,
            "op": i.f.op,
            "from": i.original,
            "to": i.replacement,
            "context": i.snippet(),
            "para": para_hash(i.para.text),  # so a newer download can repeat this (clean/replay.py)
        }
        for i in outcome.applied
    ]
    log += [
        {"doc": f.doc, "check": "markup", "group": f.kind, "op": "markup", "to": f.detail} for f in outcome.markup_fixes
    ]
    data = {"applied": log, "skipped": outcome.skipped, "metadata": outcome.meta_changes}
    data |= {"seen": outcome.seen, "declined": outcome.declined}
    return write_change_log(path, data)


def summary(outcome: Outcome) -> str:
    """'Applied 12 fixes and 3 page-structure repairs'."""
    extra = f" and {plural(len(outcome.markup_fixes), 'page-structure repair')}" if outcome.markup_fixes else ""
    if outcome.meta_changes:
        extra += f" and {plural(len(outcome.meta_changes), 'metadata change')}"
    return f"Applied {plural(len(outcome.applied), 'fix', 'fixes')}{extra}"


def write_in_library(src: Path, s: Scanned, choice: Choice, defaults: Optional[Defaults] = None) -> Report:
    """Write the cleaned book in place (original to old/), then rename and send if set up."""
    d = defaults or load_defaults()
    if s.stamp != (0, 0) and file_stamp(src) != s.stamp:
        return Report(
            f"Not saved: {shown_name(src)} changed on disk while you reviewed it. Open it again to clean the new version.",
            "error",
        )
    try:
        final, archived, other, outcome = write_in_place(
            src, choice[1], lambda out: apply_and_write(s, choice, out), expect=s.stamp
        )
    except (EpubError, MetadataError, OSError) as e:
        return Report(f"Error cleaning {shown_name(src)}: {e}. The original was not changed.", "error")
    level: Level = "information"
    warning = write_log(side_file(archived, ".changes.json"), outcome)
    message = f"{summary(outcome)} to {with_format(final)}. Original moved to {archived.parent.name}/."
    if outcome.problem:
        message += f" Made with the {outcome.how}."
        level = "warning"
    if other is not None:
        message += f" The older {with_format(other)} was moved there too."
    if warning:
        message += f" ({warning})"
        level = "warning"
    if d.rename_after_clean and d.rename_pattern:
        notes: list[str] = []
        final = rename_final(final, d.rename_pattern, notes)
        message += "".join(f" {n.strip()[:1].upper()}{n.strip()[1:]}." for n in notes)  # keep the name's case
    if not s.send_copy:
        return Report(message, level)
    sent = send_to_reader(final, d)
    return Report(f"{message} {sent.text}", "warning" if sent.level != "information" else level)


# Metadata and volumes (library mode: the new file takes the old one's place)


def save_metadata_in_library(path: Path, book: EpubBook, meta: BookMeta, stamp: tuple[int, int]) -> Report:
    """Write the edited book in place; the previous version goes to old/ with a change log."""
    if file_stamp(path) != stamp:
        return Report(f"Not saved: {shown_name(path)} changed on disk meanwhile. Edit it again.", "error")
    try:
        changes = apply_metadata(book, meta)
        if not changes:
            return Report("No metadata changed.")
        final, archived, _, _ = write_in_place(path, fmt_of(path), lambda out: write_epub(book, out), expect=stamp)
    except (MetadataError, EpubError, OSError) as e:
        return Report(f"Not saved: {e}", "error")
    warning = write_change_log(side_file(archived, ".changes.json"), {"metadata": changes})
    text = f"Saved {with_format(final)} ({plural(len(changes), 'change')}). Previous version in {OLD_DIR}/."
    return Report(f"{text} ({warning})", "warning") if warning else Report(text)


def split_in_library(
    path: Path, book: EpubBook, contents: Contents, volumes: list[Volume], pattern: str, stamp: tuple[int, int]
) -> Report:
    """Write the volumes next to the book, which moves to old/. On failure nothing changes."""
    names = volume_names(path, len(volumes))
    try:
        finals, _, _ = replace_with_many(
            path, names, lambda outs: write_volumes(book, contents, volumes, pattern, outs), expect=stamp
        )
    except (SplitError, MetadataError, EpubError, OSError) as e:
        return Report(f"Split failed, nothing was changed: {e}", "error")
    return Report(f"Made {len(finals)} volumes from {shown_name(path)}. Original moved to {OLD_DIR}/.")


# Joining parts of one story


def joined_name(plan: JoinPlan, title: Optional[str] = None) -> str:
    """File name for the joined book: its title, as KEPUB only if every part is one."""
    ext = ".kepub.epub" if all(fmt_of(p.path) == "kepub" for p in plan.parts) else ".epub"
    return fit(safe_name(title or plan.title) or "Joined", ext)


def join_details(plan: JoinPlan) -> list[str]:
    """What the joined book holds and what was left out, then the warnings."""
    chapters = sum(len(p.keep) for p in plan.parts)
    lines = [f"{plural(chapters, 'chapter')} from {plural(len(plan.parts), 'book')}."]
    if plan.repeats:
        shown = ", ".join(plan.repeats[:5]) + (", ..." if len(plan.repeats) > 5 else "")
        lines.append(f"{plural(len(plan.repeats), 'repeated chapter')} left out ({shown}).")
    return lines + plan.warnings


def join_books(plan: JoinPlan, out: Path, title: Optional[str] = None) -> Report:
    """Write the joined book to out (a new file; the parts are not changed)."""
    try:
        write_epub(build_joined(plan, title), out)
    except (JoinError, MetadataError, EpubError, OSError) as e:
        return Report(f"Join failed, nothing was written: {e}", "error")
    text = "\n".join([f"Wrote {out.name}: {join_details(plan)[0]}", *join_details(plan)[1:]])
    return Report(text, "warning" if plan.warnings else "information")


def join_in_library(plan: JoinPlan, title: str, stamps: list[tuple[int, int]]) -> Report:
    """Write the joined book into the library folder; the parts move to old/. On failure nothing changes."""
    srcs = [p.path for p in plan.parts]
    try:
        final, _, _ = replace_many_with_one(
            srcs, joined_name(plan, title), lambda out: write_epub(build_joined(plan, title), out), stamps
        )
    except (JoinError, MetadataError, EpubError, OSError) as e:
        return Report(f"Join failed, nothing was changed: {e}", "error")
    details = join_details(plan)
    text = f"Joined {len(srcs)} books into {shown_name(final)}: {details[0]} Parts moved to {OLD_DIR}/."
    return Report("\n".join([text, *details[1:]]), "warning" if plan.warnings else "information")


# Bringing in downloads


def downloads_folder(d: Defaults) -> Path:
    """Where i in the library looks for downloads: your setting, else ~/Downloads."""
    return Path(d.downloads_folder).expanduser() if d.downloads_folder else Path.home() / "Downloads"


UPDATE, FROM_OLD, NEW, SKIP = "update", "from_old", "new", "skip"
KIND_ORDER = {UPDATE: 0, FROM_OLD: 1, NEW: 2, SKIP: 3}
LOG_SUFFIX = ".changes.json"


@dataclass
class Download:
    """One file in the downloads folder and what bringing it in would do."""

    path: Path  # the file in the downloads folder
    kind: str  # UPDATE, FROM_OLD, NEW or SKIP (SKIP rows can't be ticked)
    note: str  # shown in the dialog
    target: Optional[Path] = None  # UPDATE: the library book it replaces; FROM_OLD: the change log in old/
    log: Optional[Path] = None  # UPDATE: that book's last clean log (None: default fixes)
    stamp: tuple[int, int] = (0, 0)  # UPDATE: the library book's file_stamp when listed
    ticked: bool = True


def _original(log: Path) -> Path:
    return log.with_name(log.name[: -len(LOG_SUFFIX)])


def _old_logs(old: Path, wanted: set[tuple]) -> dict[tuple, Path]:
    """The newest clean log in old/ for each wanted book its original names (stories split into volumes).
    Logs can be tens of MB: only those of a wanted book are read."""
    found: dict[tuple, Path] = {}
    logs = sorted(old.glob(f"*{LOG_SUFFIX}"), key=lambda f: f.stat().st_mtime) if old.is_dir() and wanted else []
    for log in logs:  # oldest first: newer logs win
        key = book_key(peek_metadata(_original(log))) if _original(log).is_file() else None
        if key in wanted and cleaned(log):
            found[key] = log
    return found


def _stale(path: Path, log: Path) -> bool:
    """Downloaded before the last clean: d leaves its download behind, or it is an older copy."""
    return path.stat().st_mtime < log.stat().st_mtime


def _sort_download(
    path: Path, key: Optional[tuple], library: dict[tuple, list[Path]], old: dict[tuple, Path]
) -> Download:
    matches = library.get(key, []) if key is not None else []
    if len(matches) > 1:
        return Download(path, SKIP, f"matches {len(matches)} books; use d on the right one", ticked=False)
    if matches:
        book = matches[0]
        log = find_log(book)
        row = Download(path, UPDATE, f"replaces {shown_name(book)}", target=book, log=log, stamp=file_stamp(book))
        if log is None:  # no same-story check, and your title or cover edits would not be kept
            row.note, row.ticked = f"{row.note} (never cleaned with Sift: tick to replace it)", False
        elif _stale(path, log):
            row.note, row.ticked = f"{row.note} (downloaded before your last clean of it)", False
        return row
    if key is not None and key in old:
        log = old[key]
        row = Download(path, FROM_OLD, f"new; cleaned like {shown_name(_original(log))} last time", target=log)
        if _stale(path, log):
            row.note, row.ticked = f"{row.note} (downloaded before that clean)", False
        return row
    return Download(path, NEW, "new book")


def find_downloads(folder: Path, library: Path, books: list[BookFile]) -> list[Download]:
    """Sort the EPUBs in the downloads folder: newer downloads of library books, stories whose last clean
    is in old/, new books, and files that don't open. Several downloads of one book: the newest is ticked."""
    if folder.resolve().is_relative_to(library.resolve()):
        raise ValueError("The downloads folder can't be the library folder or inside it.")
    in_library: dict[tuple, list[Path]] = {}
    for b in books:
        if (k := book_key(b.meta)) is not None:
            in_library.setdefault(k, []).append(b.path)
    files = [p for p in folder.iterdir() if p.name.casefold().endswith(".epub") and not p.name.startswith(".")]
    files = sorted((p for p in files if p.is_file()), key=lambda p: p.stat().st_mtime, reverse=True)
    metas = {p: peek_metadata(p) if zipfile.is_zipfile(p) else None for p in files}
    keys = {p: book_key(m) for p, m in metas.items()}
    old = _old_logs(library / OLD_DIR, {k for k in keys.values() if k is not None and k not in in_library})
    rows: list[Download] = []
    seen: set[Optional[tuple]] = set()
    for path in files:  # newest first
        if metas[path] is None:
            rows.append(Download(path, SKIP, "doesn't open as an EPUB (still downloading?)", ticked=False))
            continue
        key = keys[path]
        row = _sort_download(path, key, in_library, old)
        if key is not None and key in seen and row.kind != SKIP:
            row.note, row.ticked = "older download of the same book", False
        seen.add(key)
        rows.append(row)
    return sorted(rows, key=lambda r: (KIND_ORDER[r.kind], fold(shown_name(r.path))))


@dataclass
class BringRequest:
    """Bring these downloads into the library, cleaned without the review screen."""

    downloads: list[Download]  # the ticked rows (SKIP rows are ignored)
    fmt: str  # "epub" or "kepub", for new books (updates keep their book's format)
    repair: bool  # also repair page structure
    rename: bool  # rename with your pattern afterwards


def bring_in(
    req: BringRequest,
    library: Path,
    opts: ScanOptions,
    progress: Progress = no_progress,
    defaults: Optional[Defaults] = None,
) -> tuple[str, list[str]]:
    """Clean the downloads into the library, like a batch. Returns (summary, one line per book)."""
    d = defaults or load_defaults()
    lines: list[str] = []
    counts = {"updated": 0, "new": 0, "failed": 0, "stopped": 0}
    rows = [r for r in req.downloads if r.kind != SKIP]
    for k, row in enumerate(rows, 1):
        try:
            counts[_bring_one(row, f"Book {k} of {len(rows)}", req, library, opts, d, progress, lines)] += 1
        except Cancelled:  # raised only from progress calls, before anything is moved
            left = len(rows) - k + 1
            lines.append(f"Stopped: {plural(left, 'download')} left in {row.path.parent.name}/.")
            counts["stopped"] = left
            break
        except Exception as e:  # one odd book must not stop the rest
            lines.append(f"FAILED  {shown_name(row.path)}: unexpected error {e!r}.")
            counts["failed"] += 1
    total = ", ".join(f"{n} {what}" for what, n in counts.items() if n)
    return f"Downloads done: {total}.", lines


def _bring_one(
    row: Download, label: str, req: BringRequest, library: Path, opts: ScanOptions, d: Defaults,
    progress: Progress, lines: list[str],
) -> str:  # fmt: skip
    """Bring one download in. Returns the count it adds to: 'updated', 'new' or 'failed'."""
    name, folder = shown_name(row.path), row.path.parent
    stay = f"(still in {folder.name}/)"
    book_progress: Progress = lambda stage, done, total: progress(f"{label}: {name}\n{stage}", done, total)  # noqa: E731
    update = str(row.target) if row.kind == FROM_OLD or row.log else None
    try:
        s = scan_book(row.path, replace(opts, update=update), book_progress, d)
    except EpubError as e:
        lines.append(f"FAILED  {name}: {e} {stay}")
        return "failed"
    choice: Optional[Choice]
    target: Optional[Path]
    if row.kind == UPDATE and row.target is not None:
        fmt, target, expect = fmt_of(row.target), row.target, row.stamp
        choice = auto_choice(s, fmt, req.repair, [])[0] or (set(), fmt, False)  # the newer text replaces it anyway
    else:
        fmt, target, expect = req.fmt, None, (0, 0)
        choice = auto_choice(s, fmt, req.repair, [])[0]
    book_progress("Writing", 0, 0)  # the last point where a stop is safe
    if target is None:
        target = move_to(row.path, library)
        expect = file_stamp(target)
    final = target
    if choice is not None:
        try:
            final, archived, other, outcome = write_in_place(
                target, fmt, lambda out: apply_and_write(s, choice, out), expect=expect
            )
        except Exception as e:  # nothing was written; a moved download goes back where it was
            if row.kind != UPDATE:
                try:
                    with folder_lock(library):
                        move_to(target, folder, row.path.name)
                except OSError as e2:
                    stay = f"(left uncleaned in the library as {target.name}: {e2})"
            lines.append(f"FAILED  {name}: {e} {stay}")
            return "failed"
        warning = write_log(side_file(archived, ".changes.json"), outcome)
        lines.append(f"OK      {with_format(final)}: {summary(outcome)}")
        if outcome.problem:
            lines.append(f"        made with the {outcome.how}")
        if other is not None:
            lines.append(f"        the older {with_format(other)} was moved to {OLD_DIR}/")
        if warning:
            lines.append(f"        {warning}")
    else:
        lines.append(f"OK      {with_format(final)}: nothing to fix")
    if row.kind == UPDATE:
        lines.append(f"        replaced the older copy (moved to {OLD_DIR}/)")
        try:
            with folder_lock(library):
                move_to(row.path, library / OLD_DIR)
        except OSError as e:  # the book is in already; only the download stays behind
            lines.append(f"        the download could not be moved to {OLD_DIR}/ ({e}); it is still in {folder.name}/")
    if req.rename and d.rename_pattern:
        rename_final(final, d.rename_pattern, lines)
    return "updated" if row.kind == UPDATE else "new"


# Sending to a reader


def find_send_target(d: Defaults) -> Optional[Reader]:
    """Where cleaned books go: a connected e-reader, else your send folder (never one overlapping the library)."""
    return find_target(d.send_folder, get_library())


def kobo_wants_kepub(fmt: Optional[str] = None, defaults: Optional[Defaults] = None) -> bool:
    """Send EPUBs to a Kobo as KEPUB? A format given for the run (--format) wins, else your setting.
    The format picked for the saved file doesn't decide it: local files keep their format."""
    return fmt == "kepub" if fmt else (defaults or load_defaults()).kobo_as_kepub


@dataclass(frozen=True)
class Copied:
    """One book copied to a reader."""

    dest: Path  # where it is on the reader
    replaced: bool  # an older copy of it was replaced
    kept: Optional[Path] = None  # another copy that stays because you started it (or Sift can't tell)


def _send_one(path: Path, target: Reader, as_kepub: bool, d: Defaults) -> tuple[Optional[Copied], Report]:
    """Copy one book to target (KEPUB only for a Kobo). Returns (what was copied, or None if it failed; what happened)."""
    as_kepub = as_kepub and target.kind == KOBO
    try:
        copied = Copied(*send(path, target, as_kepub=as_kepub, folder=d.kobo_folder, pattern=d.rename_pattern))
    except (EpubError, OSError) as e:
        return None, Report(f"Could not copy {shown_name(path)} to {target.name}: {e}.", "error")
    except Exception as e:  # e.g. converting an odd book; the other books still go
        return None, Report(f"Could not copy {shown_name(path)} to {target.name}: unexpected error {e!r}.", "error")
    text = f"Copied {shown_name(copied.dest)} to {target.name} as {fmt_of(copied.dest).upper()}"
    text += " (replaced the older copy)." if copied.replaced else "."
    if copied.kept:
        text += " " + _kept_note(target, copied.kept)
    return copied, Report(text)


def _kept_note(target: Reader, kept: Path) -> str:
    return f"{with_format(kept)} stays there too: {kept_reason(target, kept)}."


NO_TARGET = "No e-reader found and no send folder set, so nothing was copied."


def copy_to_reader(path: Path, as_kepub: bool = False, defaults: Optional[Defaults] = None) -> Report:
    """Copy a finished book to the connected reader or your send folder.
    The format was usually chosen already; as_kepub converts a book that wasn't cleaned (Kobo only)."""
    d = defaults or load_defaults()
    target = find_send_target(d)
    if target is None:
        return Report(NO_TARGET, "error")
    return _send_one(path, target, as_kepub, d)[1]


def eject_reader(defaults: Optional[Defaults] = None) -> Optional[Report]:
    """Eject the connected reader if your settings say to. Returns what happened (None: nothing to do)."""
    reader = find_reader()
    if reader is None or not (defaults or load_defaults()).eject:
        return None
    ok, note = eject(reader)
    return Report(note, "information" if ok else "warning")


def send_to_reader(path: Path, defaults: Optional[Defaults] = None) -> Report:
    """Copy one finished book to the reader (as KEPUB for a Kobo if your settings say) and eject it."""
    d = defaults or load_defaults()
    sent = copy_to_reader(path, kobo_wants_kepub(defaults=d), d)
    note = eject_reader(d) if not sent.failed else None
    if note is None:
        return sent
    return Report(f"{sent.text} {note.text}", note.level if note.level != "information" else sent.level)


def _send_each(
    paths: list[Path], target: Reader, as_kepub: bool, d: Defaults, progress: Progress = no_progress
) -> Iterator[tuple[Optional[Copied], Report]]:
    """Copy each book to target; one failing doesn't stop the rest. A stop raises Cancelled between books."""
    for path in paths:
        progress(f"Copying {shown_name(path)} to {target.name}", 0, 0)
        yield _send_one(path, target, as_kepub, d)


def copy_then_eject(paths: list[Path], as_kepub: bool, d: Defaults, progress: Progress = no_progress) -> list[Report]:
    """Copy each book to the reader or send folder (one failing doesn't stop the rest), then eject the
    reader once if your settings say so. A stop between copies leaves it connected."""
    target = find_send_target(d)
    if target is None:
        return [Report(NO_TARGET, "error")]
    reports, copied = [], False
    try:
        for _, report in _send_each(paths, target, as_kepub, d, progress):
            reports.append(report)
            copied = copied or not report.failed
    except Cancelled:
        what = "; it was not ejected" if target.removable else ""
        reports.append(Report(f"Stopped before copying the rest to {target.name}{what}.", "warning"))
        return reports
    note = eject_reader(d) if copied and target.removable else None  # once, even if the last copy failed
    return reports + ([note] if note is not None else [])


def send_books(paths: list[Path], target: Reader, as_kepub: bool, eject_after: bool, defaults: Defaults) -> Report:
    """Copy several books to target (one failing doesn't stop the rest), then eject it if asked."""
    sent, notes, problems = [], [], []
    for copied, report in _send_each(paths, target, as_kepub, defaults):
        if copied is None:
            problems.append(report.text)
            continue
        sent.append(with_format(copied.dest) + (" (replaced)" if copied.replaced else ""))
        if copied.kept:
            notes.append(_kept_note(target, copied.kept))
    text = f"Copied to {target.name}: {', '.join(sent)}." if sent else f"Nothing copied to {target.name}."
    text += "".join(f" {n}" for n in notes)
    level: Level = "information"
    if problems:
        text += " Failed: " + " ".join(problems)
        level = "warning"
    if eject_after and target.removable:
        ok, note = eject(target)
        text += " " + note
        level = level if ok else "warning"
    return Report(text, level)


def rename_final(path: Path, pattern: str, lines: list[str]) -> Path:
    """Rename a finished book with the saved pattern, noting it in lines."""
    try:
        new = rename_book(path, pattern)
    except (OSError, RenameError) as e:
        lines.append(f"        could not rename {shown_name(path)}: {e}")
        return path
    if new is None:
        return path
    lines.append(f"        renamed to {shown_name(new)}")
    return new


# Batches


def run_batch(
    req: BatchRequest, opts: ScanOptions, progress: Progress = no_progress, defaults: Optional[Defaults] = None
) -> tuple[str, list[str]]:
    """Clean several books with their default fixes. Returns (summary, one line per book)."""
    d = defaults or load_defaults()
    lines: list[str] = []
    finals: list[Path] = []
    counts = {"cleaned": 0, "unchanged": 0, "failed": 0, "stopped": 0}
    n = len(req.paths)
    for k, src in enumerate(req.paths, 1):
        if src in finals:  # an earlier book's cleaned copy took this name; the original is in old/
            lines.append(f"-       {shown_name(src)}: moved to {OLD_DIR}/ to make way for an earlier book")
            counts["unchanged"] += 1
            continue
        try:
            final = _batch_one(src, k, n, req, opts, d, progress, lines, counts)
        except Cancelled:  # raised only from progress calls, before anything is written
            lines.append(f"Stopped: {plural(n - k + 1, 'book')} left untouched.")
            counts["stopped"] = n - k + 1
            break
        except Exception as e:  # one odd book must not stop the rest (its original is untouched)
            lines.append(f"FAILED  {shown_name(src)}: unexpected error {e!r}. The original was not changed.")
            counts["failed"] += 1
            continue
        if final is not None:
            finals.append(final)
    if req.send_copy and finals:
        lines.append("")
        lines.extend(r.text for r in copy_then_eject(finals, kobo_wants_kepub(defaults=d), d, progress))
    total = ", ".join(f"{n} {what}" for what, n in counts.items() if n)
    return f"Batch done: {total}.", lines


def _batch_one(
    src: Path,
    k: int,
    n: int,
    req: BatchRequest,
    opts: ScanOptions,
    d: Defaults,
    progress: Progress,
    lines: list[str],
    counts: dict[str, int],
) -> Optional[Path]:
    """Clean one book of a batch. Returns its final path, or None if it failed."""
    book_progress: Progress = lambda stage, done, total: progress(  # noqa: E731
        f"Book {k} of {n}: {shown_name(src)}\n{stage}", done, total
    )
    try:
        s = scan_book(src, opts, book_progress, d)
    except EpubError as e:
        lines.append(f"FAILED  {shown_name(src)}: could not open it ({e})")
        counts["failed"] += 1
        return None
    choice, unused = auto_choice(s, req.fmt, req.repair, req.skip)
    lines.extend(f"        --skip {p} matched nothing here" for p in unused)
    final = src
    if choice is not None:
        book_progress("Writing", 0, 0)  # the last point where a stop is safe
        try:
            final, archived, other, outcome = write_in_place(
                src, req.fmt, lambda out: apply_and_write(s, choice, out), expect=s.stamp
            )
        except (EpubError, MetadataError, OSError) as e:
            lines.append(f"FAILED  {shown_name(src)}: {e}. The original was not changed.")
            counts["failed"] += 1
            return None
        warning = write_log(side_file(archived, ".changes.json"), outcome)
        lines.append(f"OK      {with_format(final)}: {summary(outcome)}")
        if outcome.problem:
            lines.append(f"        made with the {outcome.how}")
        if other is not None:
            lines.append(f"        the older {with_format(other)} was moved to {OLD_DIR}/")
        if warning:
            lines.append(f"        {warning}")
        counts["cleaned"] += 1
    else:
        lines.append(f"-       {shown_name(src)}: nothing to fix")
        counts["unchanged"] += 1
    if req.rename and d.rename_pattern:
        final = rename_final(final, d.rename_pattern, lines)
    return final
