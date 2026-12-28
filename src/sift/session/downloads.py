"""Bring the downloads folder into the library."""

from __future__ import annotations

import zipfile
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Optional

from sift.common.errors import EpubError
from sift.common.filenames import fmt_of, shown_name, with_format
from sift.common.textutil import plural
from sift.epub.metadata import peek_metadata
from sift.files.history import find_log
from sift.files.history import is_clean as cleaned
from sift.files.library import OLD_DIR, BookFile, book_key, file_stamp, fold, move_to
from sift.files.locks import folder_lock
from sift.files.settings import Defaults, load_defaults
from sift.session.base import Cancelled, Choice, Progress, ScanOptions, no_progress
from sift.session.scanning import auto_choice, scan_book
from sift.session.writing import rename_final, save_in_library, summary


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
        return _update_row(path, matches[0])
    if key is not None and key in old:
        log = old[key]
        row = Download(path, FROM_OLD, f"new; cleaned like {shown_name(_original(log))} last time", target=log)
        if _stale(path, log):
            row.note, row.ticked = f"{row.note} (downloaded before that clean)", False
        return row
    near = _near_matches(key, library) if key is not None else []
    if len(near) == 1:  # one side doesn't name its series: probably the same book, so ask
        row = _update_row(path, near[0])
        row.note, row.ticked = f"replaces {shown_name(near[0])} (only one names a series: tick if it's the same)", False
        return row
    return Download(path, NEW, "new book")


def _near_matches(key: tuple, library: dict[tuple, list[Path]]) -> list[Path]:
    """Library books with this title and authors where this download or the book has no series."""
    return [p for k, paths in library.items() if k[:2] == key[:2] and not (k[2] and key[2]) for p in paths]


def _update_row(path: Path, book: Path) -> Download:
    """A download that replaces a library book; unticked when that needs a second look."""
    log = find_log(book)
    row = Download(path, UPDATE, f"replaces {shown_name(book)}", target=book, log=log, stamp=file_stamp(book))
    if log is None:  # no same-story check, and your title or cover edits would not be kept
        row.note, row.ticked = f"{row.note} (never cleaned with Sift: tick to replace it)", False
    elif _stale(path, log):
        row.note, row.ticked = f"{row.note} (downloaded before your last clean of it)", False
    return row


def find_downloads(folder: Path, library: Path, books: list[BookFile]) -> list[Download]:
    """Sort the EPUBs in the downloads folder: newer downloads of library books, stories whose last clean
    is in old/, new books, and files that don't open. Several downloads of one book: the newest is ticked."""
    if folder.resolve().is_relative_to(library.resolve()):
        raise ValueError("The downloads folder can't be the library folder or inside it.")
    in_library: dict[tuple, list[Path]] = {}
    for b in books:
        now = book_key(b.meta)
        for k in b.aliases if now is None else {now, *b.aliases}:  # its title and authors now, and before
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
            saved = save_in_library(target, s, choice, expect)
        except Exception as e:  # nothing was written; a moved download goes back where it was
            if row.kind != UPDATE:
                try:
                    with folder_lock(library):
                        move_to(target, folder, row.path.name)
                except OSError as e2:
                    stay = f"(left uncleaned in the library as {target.name}: {e2})"
            lines.append(f"FAILED  {name}: {e} {stay}")
            return "failed"
        final = saved.path
        lines.append(f"OK      {with_format(final)}: {summary(saved.outcome)}")
        lines.extend(f"        {line}" for line in saved.details())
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
