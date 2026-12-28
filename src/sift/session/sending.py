"""Copy books to a connected reader or your send folder, and eject it."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Iterator, Optional

from sift.common.errors import EpubError
from sift.common.filenames import fmt_of, shown_name, with_format
from sift.device.reader import KOBO, Reader, eject, find_reader, find_target, kept_reason, send
from sift.files.settings import Defaults, get_library, load_defaults
from sift.session.base import Cancelled, Level, Progress, Report, no_progress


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


def send_books(
    paths: list[Path],
    target: Reader,
    as_kepub: bool,
    eject_after: bool,
    defaults: Defaults,
    progress: Progress = no_progress,
) -> Report:
    """Copy several books to target (one failing doesn't stop the rest), then eject it if asked.
    A stop between copies says what got there and leaves it connected."""
    sent, notes, problems, stopped = [], [], [], False
    try:
        for copied, report in _send_each(paths, target, as_kepub, defaults, progress):
            if copied is None:
                problems.append(report.text)
                continue
            sent.append(with_format(copied.dest) + (" (replaced)" if copied.replaced else ""))
            if copied.kept:
                notes.append(_kept_note(target, copied.kept))
    except Cancelled:  # raised by progress, before the next book
        stopped = True
    text = f"Copied to {target.name}: {', '.join(sent)}." if sent else f"Nothing copied to {target.name}."
    text += "".join(f" {n}" for n in notes)
    level: Level = "information"
    if problems:
        text += " Failed: " + " ".join(problems)
        level = "warning"
    if stopped:
        left = "; it was not ejected" if target.removable else ""
        text += f" Stopped before copying the rest to {target.name}{left}."
        level = "warning"
    elif eject_after and target.removable:
        ok, note = eject(target)
        text += " " + note
        level = level if ok else "warning"
    return Report(text, level)
