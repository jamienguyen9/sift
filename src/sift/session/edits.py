"""Metadata edits, splitting into volumes and joining parts."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Optional, Union

from sift.common.errors import EpubError
from sift.common.filenames import LOG_SUFFIX, fit, fmt_of, readable, shown_name, side_file, with_format
from sift.common.textutil import plural
from sift.epub.book import EpubBook
from sift.epub.join import JoinError, JoinPlan, build_joined
from sift.epub.metadata import BookMeta, MetadataError, apply_metadata, read_metadata
from sift.epub.split import Contents, SplitError, Volume, volume_names, write_volumes
from sift.epub.writer import write_epub
from sift.files import history
from sift.files.library import OLD_DIR, file_stamp, replace_many_with_one, replace_with_many, write_in_place
from sift.files.rename import safe_name
from sift.session.base import Progress, Report, no_progress
from sift.session.writing import write_change_log


def save_metadata_in_library(path: Path, book: EpubBook, meta: BookMeta, stamp: tuple[int, int]) -> Report:
    """Write the edited book in place; the previous version goes to old/ with a change log."""
    if file_stamp(path) != stamp:
        return Report(f"Not saved: {shown_name(path)} changed on disk meanwhile. Edit it again.", "error")
    try:
        before = read_metadata(book)
        changes = apply_metadata(book, meta)
        if not changes:
            return Report("No metadata changed.")
        final, archived, _, _ = write_in_place(path, fmt_of(path), lambda out: write_epub(book, out), expect=stamp)
    except (MetadataError, EpubError, OSError) as e:
        return Report(f"Not saved: {e}", "error")
    data = history.record(history.METADATA, final, before) | {"metadata": changes}
    warning = write_change_log(side_file(archived, LOG_SUFFIX), data)
    text = f"Saved {with_format(final)} ({plural(len(changes), 'change')}). Previous version in {OLD_DIR}/."
    return Report(f"{text} ({warning})", "warning") if warning else Report(text)


def find_original(path: Path) -> Union[Path, Report]:
    """The file in old/ that the last clean of a library book replaced, or why there is none to put back."""
    found = history.last_clean(path)
    if found is None:
        return Report(f"{shown_name(path)} has no clean to undo (no change log for it in {OLD_DIR}/).", "warning")
    original = found[1]
    if original.is_file():
        return original
    return Report(f"{shown_name(path)} was not restored: {OLD_DIR}/{readable(original.name)} is gone.", "error")


def restore_original(path: Path, stamp: tuple[int, int]) -> Report:
    """Undo the last clean of a library book: the file it replaced comes back, byte for byte, and the
    cleaned copy moves to old/. Nothing is deleted."""
    found = history.last_clean(path)
    original = find_original(path)
    if found is None or isinstance(original, Report):
        return original if isinstance(original, Report) else Report("Nothing to restore.", "warning")
    try:
        final, archived, _, _ = write_in_place(
            path, fmt_of(original), lambda out: shutil.copy2(original, out), expect=stamp
        )
    except OSError as e:
        return Report(f"{shown_name(path)} was not restored: {e}", "error")
    text = (
        f"Restored {with_format(final)} from {OLD_DIR}/{readable(original.name)}. "
        f"The cleaned copy is in {OLD_DIR}/{readable(archived.name)}."
    )
    if history.mark_restored(found[0]):
        return Report(text)
    return Report(f"{text} (warning: the change log could not be updated)", "warning")


def split_in_library(
    path: Path,
    book: EpubBook,
    contents: Contents,
    volumes: list[Volume],
    pattern: str,
    stamp: tuple[int, int],
    progress: Progress = no_progress,
) -> Report:
    """Write the volumes next to the book, which moves to old/. On failure nothing changes."""
    names = volume_names(path, len(volumes))
    try:
        finals, _, _ = replace_with_many(
            path, names, lambda outs: write_volumes(book, contents, volumes, pattern, outs, progress), expect=stamp
        )
    except (SplitError, MetadataError, EpubError, OSError) as e:
        return Report(f"Split failed, nothing was changed: {e}", "error")
    return Report(f"Made {len(finals)} volumes from {shown_name(path)}. Original moved to {OLD_DIR}/.")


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
