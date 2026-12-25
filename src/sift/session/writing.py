"""Apply the picks, write the book and its change log, rename it."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Optional

from sift.clean.apply import apply_fixes
from sift.clean.markup import repair_markup
from sift.clean.replay import all_paragraphs, declined_string, para_hash, seen_string
from sift.common.errors import EpubError
from sift.common.filenames import shown_name, side_file, with_format
from sift.common.textutil import plural
from sift.epub.kepub import make_kepub
from sift.epub.metadata import MetadataError, apply_metadata
from sift.epub.writer import write_epub
from sift.files.library import file_stamp, write_in_place
from sift.files.rename import RenameError, rename_book
from sift.files.settings import Defaults, load_defaults
from sift.session.base import Choice, Level, Outcome, Report, Scanned
from sift.session.sending import send_to_reader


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
        | ({"offered": i.f.replacement} if i.replacement != i.f.replacement else {})  # you typed your own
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
