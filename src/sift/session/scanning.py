"""Load and scan a book, repeat a last clean, and keep what the review picked."""

from __future__ import annotations

import itertools
import json
import re
from pathlib import Path
from typing import Optional

from sift.clean.cache import load_scan, save_choices, save_scan, scan_key
from sift.clean.fixlist import load_fixes
from sift.clean.issues import Issue, Op
from sift.clean.markup import MarkupFix, markup_summary, repair_markup
from sift.clean.replay import load_decisions, para_hash, replay
from sift.clean.rules import load_rules
from sift.clean.scan import group_issues, scan
from sift.clean.spell import SpellBackend
from sift.common.config import Config, default_ignore_file, legacy_ignore_file, read_words
from sift.common.errors import EpubError
from sift.common.filenames import book_stem, shown_name, side_file
from sift.common.textutil import normalize_lang, plural
from sift.epub.book import HEADINGS, EpubBook
from sift.epub.metadata import MetadataError, read_metadata
from sift.epub.xmlutil import local
from sift.files.library import OLD_DIR, file_stamp
from sift.files.settings import Defaults, load_defaults
from sift.session.base import (
    CHANGES_DIR,
    Choice,
    Progress,
    Report,
    ReviewResult,
    Scanned,
    ScanOptions,
    log_path,
    no_progress,
)

CHECKING = "Checking (the first part takes a while on big books)"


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
    if opts.fixes:
        cfg.fixes = load_fixes(Path(opts.fixes).expanduser())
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
