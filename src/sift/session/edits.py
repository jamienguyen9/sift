"""Metadata edits, splitting into volumes and joining parts."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from sift.common.errors import EpubError
from sift.common.filenames import fit, fmt_of, shown_name, side_file, with_format
from sift.common.textutil import plural
from sift.epub.book import EpubBook
from sift.epub.join import JoinError, JoinPlan, build_joined
from sift.epub.metadata import BookMeta, MetadataError, apply_metadata
from sift.epub.split import Contents, SplitError, Volume, volume_names, write_volumes
from sift.epub.writer import write_epub
from sift.files.library import OLD_DIR, file_stamp, replace_many_with_one, replace_with_many, write_in_place
from sift.files.rename import safe_name
from sift.session.base import Report
from sift.session.writing import write_change_log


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
