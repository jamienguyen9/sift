"""Clean several books unattended."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from sift.common.errors import EpubError
from sift.common.filenames import shown_name, side_file, with_format
from sift.common.textutil import plural
from sift.epub.metadata import MetadataError
from sift.files.library import OLD_DIR, write_in_place
from sift.files.settings import Defaults, load_defaults
from sift.session.base import BatchRequest, Cancelled, Progress, ScanOptions, no_progress
from sift.session.scanning import auto_choice, scan_book
from sift.session.sending import copy_then_eject, kobo_wants_kepub
from sift.session.writing import apply_and_write, rename_final, summary, write_log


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
