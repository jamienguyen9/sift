"""The steps every front end shares: scan a book, save review picks, apply and write, batch.
Nothing here prints or draws: progress goes to a callback and messages are returned."""

from __future__ import annotations

import argparse
import itertools
import json
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from sift.clean.apply import apply_fixes
from sift.clean.cache import load_scan, save_choices, save_scan, scan_key
from sift.clean.issues import Issue, IssueGroup
from sift.clean.markup import MarkupFix, markup_summary, repair_markup
from sift.clean.rules import load_rules
from sift.clean.scan import group_issues, scan
from sift.clean.spell import SpellBackend
from sift.common.config import Config, default_ignore_file, legacy_ignore_file, read_words
from sift.common.errors import EpubError
from sift.common.textutil import normalize_lang
from sift.device.kobo import eject, find_kobo, send
from sift.epub.book import EpubBook
from sift.epub.kepub import make_kepub
from sift.epub.metadata import BookMeta, MetadataError, apply_metadata
from sift.epub.writer import write_epub
from sift.files.library import OLD_DIR, file_stamp, fmt_of, shown_name, side_file, with_format, write_in_place
from sift.files.rename import RenameError, rename_book
from sift.files.settings import Defaults, load_defaults

Choice = tuple[set[int], str, bool]  # (selected issue ids, "epub" or "kepub", repair markup)
Progress = Callable[[str, int, int], None]  # (what is happening, done, total)
CHECKING = "Checking (the first part takes a while on big books)"


class Cancelled(Exception):
    """Raised by a Progress callback to stop a job at a safe point (nothing half written)."""


def no_progress(stage: str, done: int, total: int) -> None:
    """A Progress that shows nothing."""


@dataclass
class Scanned:
    """A loaded and scanned book, ready for review."""

    book: EpubBook
    cfg: Config
    issues: list[Issue]
    sections: dict[str, list[IssueGroup]]
    markup: str
    cache_key: Optional[str] = None  # where this scan is saved (None = not saved)
    notes: list[str] = field(default_factory=list)  # warnings and "used the saved scan"
    meta_edit: Optional[BookMeta] = None  # metadata changes made in the review screen
    send_kobo: bool = False  # copy the result to a connected Kobo and eject it
    stamp: tuple[int, int] = (0, 0)  # the file's size and change time when it was read
    markup_fixes: list[MarkupFix] = field(default_factory=list)  # what markup sums up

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
    send_kobo: bool = False


@dataclass
class Outcome:
    """What was written."""

    applied: list[Issue]
    skipped: list[str]
    markup_fixes: list[MarkupFix]
    meta_changes: list[str]
    how: str


@dataclass
class BatchRequest:
    """Clean these books without the review screen, using the default fixes."""

    paths: list[Path]
    fmt: str  # "epub" or "kepub"
    repair: bool  # also repair page structure
    send_kobo: bool  # copy the results to the Kobo, then eject it
    rename: bool  # rename the results with the saved pattern


# Scanning


def default_options() -> argparse.Namespace:
    """Scan options as if none were given on the command line."""
    return argparse.Namespace(
        lang=None,
        no_spelling=False,
        grammar=False,
        lt_remote=None,
        lt_public=False,
        lt_spelling=False,
        ignore_words=None,
        spell_freq_ignore=None,
        rules=None,
        no_rules=False,
        no_cache=False,
    )


def ignore_file(a: argparse.Namespace) -> Path:
    """Where new ignored words are saved."""
    return Path(a.ignore_words) if a.ignore_words else default_ignore_file()


def scan_book(src: Path, a: argparse.Namespace, progress: Progress = no_progress) -> Scanned:
    """Load and scan a book. Raises EpubError for unusable files.
    Options come from the command line, else your defaults; a saved scan is reused."""
    d = load_defaults()
    stamp = file_stamp(src)
    book = EpubBook(src)
    cfg = Config(
        lang=normalize_lang(a.lang or d.lang or "") or book.language or "en-US",
        spelling=d.spelling and not a.no_spelling,
        grammar=a.grammar or a.lt_public or bool(a.lt_remote),
        lt_remote=a.lt_remote,
        lt_public=a.lt_public,
        lt_spelling=a.lt_spelling,
        spell_freq_ignore=d.spell_freq_ignore if a.spell_freq_ignore is None else a.spell_freq_ignore,
        ignore=read_words(default_ignore_file()) | read_words(legacy_ignore_file()) | read_words(ignore_file(a)),
    )
    if not a.no_rules:
        cfg.rules, problems = load_rules(Path(a.rules).expanduser() if a.rules else None)
        cfg.warnings.extend(problems)  # a broken rule is skipped and reported, never fatal
    progress("Loading dictionaries", 0, 1)
    cfg.spell = SpellBackend.create(cfg) if cfg.spelling else None
    key = scan_key(src, cfg) if d.cache and not a.no_cache else None
    total, done = len(book.spine), 0

    def read_tick() -> None:
        nonlocal done
        done += 1
        progress(f"Reading {shown_name(src)}", done, total)

    book.load(cfg.base_lang, read_tick)
    notes: list[str] = []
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
        notes.append("Used the saved scan of this book (--no-cache to scan again).")
    progress("Checking page structure", 0, 1)
    fixes = repair_markup(book, apply=False)
    notes = list(dict.fromkeys(f"warning: {w}" for w in cfg.warnings + book.errors)) + notes
    return Scanned(
        book, cfg, issues, group_issues(issues), markup_summary(fixes), key, notes, stamp=stamp, markup_fixes=fixes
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


def pending_markup(s: Scanned, chosen: set[int]) -> str:
    """The page-structure summary for these picks: problems inside a paragraph or chapter that a
    chosen fix removes don't count (2,334 footers with align="center" go anyway)."""
    if not s.markup_fixes:
        return s.markup
    gone = {id(i.para.block) for i in s.issues if i.id in chosen and i.f.op == "remove_block"}
    gone_docs = {i.para.doc.href for i in s.issues if i.id in chosen and i.f.op == "remove_doc"}

    def left(f: MarkupFix) -> bool:
        if f.doc in gone_docs:
            return False
        return f.el is None or not any(id(e) in gone for e in itertools.chain([f.el], f.el.iterancestors()))

    return markup_summary([f for f in s.markup_fixes if left(f)])


# After the review


def save_review(s: Scanned, r: ReviewResult, a: argparse.Namespace) -> list[str]:
    """Remember the picks, save newly ignored words, keep metadata edits. Returns messages."""
    if s.cache_key:
        save_choices(s.cache_key, s.issues, r.selected)  # reopening the book restores these picks
    s.meta_edit, s.send_kobo = r.meta_edit, r.send_kobo
    if not r.new_ignores:
        return []
    path = ignore_file(a)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        old = path.read_bytes() if path.is_file() else b""
        with path.open("a", encoding="utf-8") as fh:  # a hand-edited list may lack its last line break
            fh.write(
                ("\n" if old and not old.endswith(b"\n") else "") + "".join(f"{w}\n" for w in sorted(r.new_ignores))
            )
    except OSError as e:
        return [f"warning: could not save ignore list: {e}"]
    return [f"Added {len(r.new_ignores)} word(s) to {path}"]


# Writing


def apply_and_write(s: Scanned, choice: Choice, out: Path) -> Outcome:
    """Apply the chosen fixes and write the book to out (EPUB or KEPUB)."""
    chosen_ids, fmt, repair = choice
    applied, skipped = apply_fixes((i for i in s.issues if i.id in chosen_ids), s.book)
    markup_fixes = repair_markup(s.book, apply=True) if repair else []
    meta_changes = apply_metadata(s.book, s.meta_edit) if s.meta_edit else []
    how = make_kepub(s.book, out) if fmt == "kepub" else (write_epub(s.book, out) or "epub writer")
    return Outcome(applied, skipped, markup_fixes, meta_changes, how)


def backup(out: Path) -> Optional[Path]:
    """Copy an existing out to out.bak (or out.2.bak...) before it is replaced. Returns the copy."""
    if not out.exists():
        return None
    bak, n = side_file(out, ".bak"), 2
    while bak.exists():
        bak, n = side_file(out, f".{n}.bak"), n + 1
    shutil.copy2(out, bak)
    return bak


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
        }
        for i in outcome.applied
    ]
    log += [
        {"doc": f.doc, "check": "markup", "group": f.kind, "op": "markup", "to": f.detail} for f in outcome.markup_fixes
    ]
    data = {"applied": log, "skipped": outcome.skipped, "metadata": outcome.meta_changes}
    try:
        path.write_text(json.dumps(data, ensure_ascii=False, indent=1), "utf-8")
    except OSError as e:  # the book itself is already written
        return f"warning: could not save the change log {path.name}: {e}"
    return None


def summary(outcome: Outcome) -> str:
    """'Applied 12 fix(es) and 3 page-structure repair(s)'."""
    extra = f" and {len(outcome.markup_fixes)} page-structure repair(s)" if outcome.markup_fixes else ""
    if outcome.meta_changes:
        extra += f" and {len(outcome.meta_changes)} metadata change(s)"
    return f"Applied {len(outcome.applied)} fix(es){extra}"


def write_in_library(src: Path, s: Scanned, choice: Choice) -> str:
    """Write the cleaned book in place (original to old/), then rename and send if set up.
    Returns a one-line message for the library."""
    if s.stamp != (0, 0) and file_stamp(src) != s.stamp:
        return f"Not saved: {shown_name(src)} changed on disk while you reviewed it. Open it again to clean the new version."
    try:
        final, archived, other, outcome = write_in_place(
            src, choice[1], lambda out: apply_and_write(s, choice, out), expect=s.stamp
        )
    except (EpubError, MetadataError, OSError) as e:
        return f"Error cleaning {shown_name(src)}: {e}. The original was not changed."
    warning = write_log(side_file(archived, ".changes.json"), outcome)
    message = f"{summary(outcome)} to {with_format(final)}. Original moved to {archived.parent.name}/."
    if "(" in outcome.how:  # 'built-in converter (kepubify failed: ...)'
        message += f" Made with the {outcome.how}."
    if other is not None:
        message += f" The older {with_format(other)} was moved there too."
    if warning:
        message += f" ({warning})"
    d = load_defaults()
    if d.rename_after_clean and d.rename_pattern:
        notes: list[str] = []
        final = rename_final(final, d.rename_pattern, notes)
        message += "".join(f" {n.strip()[:1].upper()}{n.strip()[1:]}." for n in notes)  # keep the name's case
    return message + (" " + send_to_kobo(final) if s.send_kobo else "")


def kobo_wants_kepub(fmt: Optional[str] = None) -> bool:
    """Send EPUBs to the Kobo as KEPUB? A format given for the run (--format) wins, else your setting.
    The format picked for the saved file doesn't decide it: local files keep their format."""
    return fmt == "kepub" if fmt else load_defaults().kobo_as_kepub


def copy_to_kobo(path: Path, as_kepub: bool = False) -> tuple[bool, str]:
    """Copy a finished book to the connected Kobo. Returns (worked, what happened).
    The format was usually chosen already; as_kepub converts a book that wasn't cleaned."""
    kobo = find_kobo()
    if kobo is None:
        return False, "No Kobo found, so nothing was copied to it."
    try:
        dest, replaced, kept = send(path, kobo, as_kepub=as_kepub)
    except (EpubError, OSError) as e:
        return False, f"Could not copy {shown_name(path)} to {kobo.name}: {e}."
    except Exception as e:  # e.g. converting an odd book; the other books still go
        return False, f"Could not copy {shown_name(path)} to {kobo.name}: unexpected error {e!r}."
    message = f"Copied {shown_name(dest)} to {kobo.name} as {fmt_of(dest).upper()}"
    message += " (replaced the older copy)." if replaced else "."
    if kept:
        message += f" {with_format(kept)} stays on it too: you have started reading that copy."
    return True, message


def eject_kobo() -> str:
    """Eject the connected Kobo if your settings say to. Returns what happened, or ''."""
    kobo = find_kobo()
    return eject(kobo)[1] if kobo is not None and load_defaults().eject else ""


def send_to_kobo(path: Path) -> str:
    """Copy one finished book to the connected Kobo (as KEPUB if your settings say) and eject it.
    Returns what happened."""
    worked, message = copy_to_kobo(path, kobo_wants_kepub())
    note = eject_kobo() if worked else ""
    return f"{message} {note}" if note else message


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


def run_batch(req: BatchRequest, a: argparse.Namespace, progress: Progress = no_progress) -> tuple[str, list[str]]:
    """Clean several books with their default fixes. Returns (summary, one line per book)."""
    d = load_defaults()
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
            final = _batch_one(src, k, n, req, a, d, progress, lines, counts)
        except Cancelled:  # raised only from progress calls, before anything is written
            lines.append(f"Stopped: {n - k + 1} book(s) left untouched.")
            counts["stopped"] = n - k + 1
            break
        except Exception as e:  # one odd book must not stop the rest (its original is untouched)
            lines.append(f"FAILED  {shown_name(src)}: unexpected error {e!r}. The original was not changed.")
            counts["failed"] += 1
            continue
        if final is not None:
            finals.append(final)
    if req.send_kobo and finals:
        lines.append("")
        copied, as_kepub = False, kobo_wants_kepub()
        for f in finals:
            try:
                progress(f"Copying {shown_name(f)} to the Kobo", 0, 0)
            except Cancelled:
                lines.append("Stopped before copying the rest to the Kobo; it was not ejected.")
                break
            worked, message = copy_to_kobo(f, as_kepub)
            copied = copied or worked
            lines.append(message)
        else:
            note = eject_kobo() if copied else ""  # once, even if the last copy failed
            if note:
                lines.append(note)
    total = ", ".join(f"{n} {what}" for what, n in counts.items() if n)
    return f"Batch done: {total}.", lines


def _batch_one(
    src: Path,
    k: int,
    n: int,
    req: BatchRequest,
    a: argparse.Namespace,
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
        s = scan_book(src, a, book_progress)
    except EpubError as e:
        lines.append(f"FAILED  {shown_name(src)}: could not open it ({e})")
        counts["failed"] += 1
        return None
    ids = {i.id for i in s.issues if i.default and i.fixable}
    final = src
    if ids or (s.markup and req.repair):
        choice = (ids, req.fmt, req.repair)
        book_progress("Writing", 0, 0)  # the last point where a stop is safe
        try:
            final, archived, other, outcome = write_in_place(
                src, req.fmt, lambda out: apply_and_write(s, choice, out), expect=s.stamp
            )
        except (EpubError, MetadataError, OSError) as e:
            lines.append(f"FAILED  {shown_name(src)}: {e}. The original was not changed.")
            counts["failed"] += 1
            return None
        write_log(side_file(archived, ".changes.json"), outcome)
        lines.append(f"OK      {with_format(final)}: {summary(outcome)}")
        if "(" in outcome.how:
            lines.append(f"        made with the {outcome.how}")
        if other is not None:
            lines.append(f"        the older {with_format(other)} was moved to {OLD_DIR}/")
        counts["cleaned"] += 1
    else:
        lines.append(f"-       {shown_name(src)}: nothing to fix")
        counts["unchanged"] += 1
    if req.rename and d.rename_pattern:
        final = rename_final(final, d.rename_pattern, lines)
    return final
