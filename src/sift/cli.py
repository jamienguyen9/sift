"""Command-line entry point: runs the command cliargs parsed (`sift BOOK` cleans, plain `sift` opens
the library). Usage mistakes exit 2 before any book is read or written."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Optional

from rich.console import Console
from rich.markup import escape
from rich.progress import Progress, TaskID

from sift import session
from sift.clean.fixlist import numbered
from sift.clean.issues import IssueGroup
from sift.clean.rules import book_paragraphs, load_rules, report, rules_file
from sift.cliargs import parse
from sift.common.errors import EpubError
from sift.common.filenames import fmt_of, unique_path
from sift.common.textutil import normalize_lang, plural
from sift.detect.cache import clear_cache
from sift.device.reader import eject, find_kobo
from sift.epub.book import EpubBook
from sift.epub.join import JoinError, plan_join
from sift.epub.metadata import MetadataError, apply_metadata, parse_assignments, read_metadata, with_changes
from sift.epub.split import SplitError, plan_volumes, read_contents, volume_names, write_volumes
from sift.epub.writer import output_path, write_epub
from sift.files import history
from sift.files.locks import unregister
from sift.files.settings import forget_library, get_library, load_defaults, set_library, settings_problem

if TYPE_CHECKING:
    from sift.tui.base import SiftApp
from sift.session import (
    Report,
    Scanned,
    ScanOptions,
    backup,
    join_books,
    joined_name,
    log_path,
    save_beside,
    send_to_reader,
    summary,
    write_change_log,
)


class RichProgress:
    """Shows a session Progress as Rich progress bars in the terminal."""

    def __init__(self) -> None:
        self.bars = Progress(console=Console(stderr=True))  # stdout is for the report itself
        self.tasks: dict[str, TaskID] = {}

    def __enter__(self) -> "RichProgress":
        self.bars.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self.finish()
        self.bars.stop()

    def finish(self) -> None:
        """Show every step so far as done (a new step means the older ones finished)."""
        for task in self.bars.tasks:
            self.bars.update(task.id, total=task.total or 1, completed=task.total or 1)

    def __call__(self, stage: str, done: int, total: int) -> None:
        if stage not in self.tasks:
            self.finish()
            self.tasks[stage] = self.bars.add_task(escape(stage), total=total or None)  # "[...]" in names
        self.bars.update(self.tasks[stage], completed=done, total=total or None)


def show_backup(bak: Optional[Path]) -> None:
    """Say so when an earlier output was kept beside the new one."""
    if bak:
        print(f"Kept the earlier output as {bak.name}.")


def say(report: Report) -> None:
    """Print a session Report: information to stdout, warnings and errors to stderr."""
    print(report.text, file=sys.stdout if report.level == "information" else sys.stderr)


def scan_book(src: Path, a: argparse.Namespace) -> Scanned:
    """Scan with progress bars in the terminal, then print warnings and a summary.
    Progress and notes go to stderr, so `sift report BOOK > report.txt` holds only the report."""
    with RichProgress() as progress:
        s = session.scan_book(src, ScanOptions.from_args(a), progress)
    for note in s.notes:
        print(note.text, file=sys.stderr)
    print(s.stats())
    return s


def print_report(book: EpubBook, sections: dict[str, list[IssueGroup]], examples: Optional[int] = None) -> None:
    """Print the grouped issues (used by sift report); examples adds lines from the book."""
    for name, gs in sections.items():
        print(f"\n== {name} ==")
        for g in gs:
            sel = sum(i.ticked for i in g.issues)
            mark = "x" if sel == len(g.issues) else "-" if sel else " "
            name = f"({g.checker.id}) " if examples is not None else ""
            print(f"  [{mark}] {name}{g.checker.title}: {g.key} - {g.stats(book)}")
            for i in g.issues[: examples or 0]:
                print(f"        {i.para.doc.short}: {i.snippet()}")


def report_command(a: argparse.Namespace) -> int:
    """sift report: print what a scan finds; nothing is written."""
    try:
        s = scan_book(Path(a.book), a)
    except EpubError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    print_report(s.book, s.sections, (3 if a.examples is None else a.examples) if a.context else None)
    markup = session.pending_markup(s, s.ticked_ids())
    if markup:  # what is left once the ticked fixes are in
        print(f"\n== Page structure (fixed only when chosen at the end) ==\n{markup}")
    return 0


def clean_one(src: Path, a: argparse.Namespace) -> int:
    """Single-file mode: scan and review in the app, then write <name>.fixed.epub next to it."""
    from sift.tui.app import FixerApp  # imported here: the UI and font tools are slow to load

    if not src.is_file():
        print(f"File not found: {src}", file=sys.stderr)
        return 2
    app = FixerApp(src=src, options=ScanOptions.from_args(a), output=a.output)
    result = app.run()
    leave_if_abandoned(app)
    if result is None or isinstance(result, str):
        print(result or "No changes made.", file=sys.stderr if result else sys.stdout)
        return 1 if result else 0
    s, r = result
    if r is None:
        print(f"{src.name}: nothing to fix.")
        return 0
    for note in session.save_review(s, r, ScanOptions.from_args(a)):
        say(note)
    if r.choice is None:
        print("No changes made.")
        return 0
    try:
        out = output_path(src, a.output, r.choice[1])
        show_backup(backup(out))
        print(f"Writing {out.name}...")
        saved = save_beside(s, r.choice, out)
    except (EpubError, MetadataError, OSError) as e:
        print(f"Error writing output: {e}", file=sys.stderr)
        return 1
    if saved.warning:
        print(saved.warning, file=sys.stderr)
    outcome = saved.outcome
    print(f"{summary(outcome)}, skipped {len(outcome.skipped)}. Wrote {out} via {outcome.how}.")
    if s.send_copy:
        say(send_to_reader(out))
    return 0


def edit_one(src: Path, a: argparse.Namespace) -> int:
    """sift meta: `--set FIELD=VALUE`, or the form. Writes <name>.fixed.epub."""
    from sift.tui.metadata import MetadataApp  # imported here: the UI and font tools are slow to load

    if not src.is_file():
        print(f"File not found: {src}", file=sys.stderr)
        return 2
    try:
        book = EpubBook(src)
        meta = read_metadata(book)
        new = with_changes(meta, parse_assignments(a.set)) if a.set else MetadataApp(meta, src.name).run()
        if new is None:
            print("No changes made.")
            return 0
        changes = apply_metadata(book, new)
        if not changes:
            print("Nothing changed.")
            return 0
        out = output_path(src, a.output, fmt_of(src))
        show_backup(backup(out))
        write_epub(book, out)
    except (EpubError, MetadataError, OSError) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    data = history.record(history.METADATA, out, meta) | {"metadata": changes}
    warning = write_change_log(log_path(out), data)
    if warning:  # the book itself is written
        print(warning, file=sys.stderr)
    print("\n".join(f"  {c}" for c in changes))
    print(f"Wrote {out}.")
    return 0


def auto_one(src: Path, a: argparse.Namespace, finals: list[Path]) -> int:
    """clean --auto: clean one file with the default fixes, no review. Writes <name>.fixed.epub.
    Adds the book to finals (what --to-reader copies)."""
    d = load_defaults()
    fmt = a.format or (d.format if d.format != "ask" else fmt_of(src))  # "ask": keep the source's format
    try:
        s = scan_book(src, a)
        choice, unused = session.auto_choice(s, fmt, d.repair_markup, a.skip or [], a.include or [])
        for pattern in unused:
            print(f"warning: {pattern} matched nothing in {src.name}", file=sys.stderr)
        if choice is None:
            print(f"{src.name}: nothing to fix.")
            finals.append(src)
            return 0
        out = output_path(src, a.output, fmt)
        show_backup(backup(out))
        saved = save_beside(s, choice, out)
    except (EpubError, MetadataError, OSError) as e:
        print(f"Error with {src.name}: {e}", file=sys.stderr)
        return 1
    if saved.warning:
        print(saved.warning, file=sys.stderr)
    skipped = len(saved.outcome.skipped)
    print(f"{summary(saved.outcome)}, skipped {skipped}. Wrote {out} via {saved.outcome.how}.")
    finals.append(out)
    return 0


def names_a_folder(output: str) -> bool:
    """True if -o means a folder (it ends in a slash, or already is one), so several books fit in it."""
    return output.endswith(("/", "\\")) or Path(output).expanduser().is_dir()


def auto_many(a: argparse.Namespace) -> int:
    """clean --auto on every file, then --to-reader copies what came out and ejects the reader once."""
    if a.to_reader and session.find_send_target(load_defaults()) is None:
        print("No e-reader found and no send folder set. Plug it in and tap Connect on it.", file=sys.stderr)
        return 2
    finals: list[Path] = []
    code = 0
    for f in a.epub:
        try:
            result = auto_one(Path(f), a, finals)
        except Exception as e:  # one odd book must not stop the rest; outputs are written whole or not at all
            print(f"Error with {Path(f).name}: unexpected error {e!r}. The original was not changed.", file=sys.stderr)
            result = 1
        code = max(code, result)
    if a.to_reader:
        for note in session.copy_then_eject(finals, session.kobo_wants_kepub(a.format), load_defaults()):
            say(note)
            code = max(code, 1) if note.failed else code
    return code


def fonts_command(a: argparse.Namespace) -> int:
    """sift fonts: report each family; with --to-kobo or --out, prepare and copy them."""
    from sift.device.fonts import (  # imported here: the UI and font tools are slow to load
        FontError,
        install,
        prepare,
        read_fonts,
    )

    families, problems = read_fonts([Path(p).expanduser() for p in a.fonts])
    for p in problems:
        print(f"skipped: {p}", file=sys.stderr)
    if not families:
        print("No fonts found.", file=sys.stderr)
        return 1
    fix = not a.no_kobo_fix and load_defaults().kobo_font_fix
    kobo = find_kobo() if a.to_reader else None
    if a.to_reader and kobo is None:
        print("No Kobo found. Plug it in and tap Connect on the Kobo.", file=sys.stderr)
        return 2
    out = Path(a.out).expanduser() if a.out else None
    failed = 0
    for fam in families:
        styles = ", ".join(fam.pick()) or "none usable"
        print(f"{fam.name}: {styles}; kerning: {fam.kerning}")
        for note in fam.notes():
            print(f"    {note}")
        if not (kobo or out):
            continue
        try:
            prepared = prepare(fam, kobo_fix=fix)
            if kobo:
                written, replaced = install(kobo, prepared)
                where = f"{kobo.name}" + (" (replaced an older version: restart the Kobo)" if replaced else "")
            elif out is not None:
                out.mkdir(parents=True, exist_ok=True)
                for name, data in prepared.files.items():
                    unique_path(out / name).write_bytes(data)
                where = str(out)
        except (FontError, OSError) as e:
            print(f"    could not prepare it: {e}", file=sys.stderr)
            failed += 1
            continue
        print(f"    -> {prepared.name}: {plural(len(prepared.files), 'file')} to {where}. " + "; ".join(prepared.notes))
    if kobo and load_defaults().eject:
        print(eject(kobo)[1])
    return 1 if failed else 0


def list_kobo_fonts() -> int:
    """sift fonts --list: the font families on the connected Kobo."""
    from sift.device.fonts import KOBO_FONTS_DIR, device_fonts  # imported here: the UI and font tools are slow to load

    kobo = find_kobo()
    if kobo is None:
        print("No Kobo found. Plug it in and tap Connect on the Kobo.", file=sys.stderr)
        return 2
    families = device_fonts(kobo)
    for d in families:
        print(f"{d.name}: {', '.join(f.name for f in d.files)}")
    print(f"{len(families)} font families in {kobo.root / KOBO_FONTS_DIR}")
    return 0


def list_themes() -> int:
    """sift themes: every theme name, the current one marked, and problems in themes.toml."""
    from sift.tui.theme import (  # imported here: the UI and font tools are slow to load
        available_themes,
        load_user_themes,
        themes_file,
    )

    names, problems = available_themes()
    current = load_defaults().theme
    yours = {t.name for t in load_user_themes()[0]}
    for name in names:
        tags = [t for t, on in (("current", name == current), ("yours", name in yours)) if on]
        print(f"{'*' if name == current else ' '} {name}" + (f"  ({', '.join(tags)})" if tags else ""))
    path = themes_file()
    print(f"\nYour themes: {path}" + ("" if path.exists() else " (not created yet: Settings > Create example)"))
    for p in problems:
        print(f"problem: {p}", file=sys.stderr)
    return 1 if problems else 0


def test_rules_command(src: Path, a: argparse.Namespace) -> int:
    """sift rules: what each rule would change in a book (nothing is written)."""
    rules, problems = load_rules(Path(a.rules).expanduser() if a.rules else None)
    for p in problems:
        print(f"problem: {p}", file=sys.stderr)
    for r in rules:
        if r.warning:
            print(f"warning: {r.name}: {r.warning}", file=sys.stderr)
    if not rules:
        print(f"No rules to test. Write some in {rules_file()} (or press u in the library).")
        return 1 if problems else 0
    try:
        book = EpubBook(src)
        book.load(normalize_lang(a.lang or "") or book.language or "en")
    except (EpubError, OSError) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    title = read_metadata(book).title
    for rep in report(rules, title, src.name, book_paragraphs(book)):
        if not rep.applies:
            print(f"{rep.rule.name}: not for this book (books = {rep.rule.books})")
            continue
        print(
            f"{rep.rule.name}: {plural(rep.count, 'match', 'matches')}"
            + (" (not ticked by default)" if not rep.rule.selected else "")
        )
        for ex in rep.examples:
            print(f"    {ex}")
    print("Counted in the text as it is: cleaning also matches text that other fixes change.")
    return 1 if problems else 0


def list_chapters(src: Path) -> int:
    """sift chapters: print each chapter's number and title, to help choose split ranges."""
    try:
        contents = read_contents(EpubBook(src))
    except (EpubError, OSError) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    how = "numbers from the chapter titles" if contents.numbered else "numbered by position"
    print(
        f"{len(contents.chapters)} chapters ({how}); {plural(len(contents.front), 'front-matter file')} in every volume."
    )
    try:
        for c in contents.chapters:
            print(f"{c.number:>6}  {c.label}")
    except BrokenPipeError:  # piped into `head` or `less`, which stopped reading early
        sys.stdout = open(os.devnull, "w")
    return 0


def print_text(src: Path) -> int:
    """sift text: print each body paragraph as ID, tab, text (what a fix list refers to)."""
    try:
        book = EpubBook(src)
        book.load(book.language or "en")
    except (EpubError, OSError) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    for problem in book.errors:  # a chapter left out here can't be proofread
        print(f"warning: {problem}", file=sys.stderr)
    try:
        for ident, _, shown in numbered(book):
            print(f"{ident}\t{shown}")
    except BrokenPipeError:  # piped into `head` or `less`, which stopped reading early
        sys.stdout = open(os.devnull, "w")
    return 0


def split_one(src: Path, a: argparse.Namespace) -> int:
    """sift split: write the volumes next to the book. The book itself is not changed."""
    try:
        book = EpubBook(src)
        contents = read_contents(book)
        vols, warnings = plan_volumes(a.split, contents)
        outs = [unique_path(src.with_name(n)) for n in volume_names(src, len(vols))]
        for w in warnings:
            print(f"warning: {w}")
        titles = write_volumes(book, contents, vols, a.split_title, outs)
    except (SplitError, MetadataError, EpubError, OSError) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    for v, out, t in zip(vols, outs, titles):
        print(f"  {out.name}: chapters {v.first}-{v.last} ({len(v.chapters)}), {t}")
    print(f"Wrote {len(outs)} volumes.")
    return 0


def leave_if_abandoned(app: SiftApp) -> None:
    """End the process now if the user quit during a stuck scan (it would wait for that thread)."""
    if app.abandoned:
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(0)


def join_command(a: argparse.Namespace) -> int:
    """sift join: write one book from the parts, next to the first one. The parts are not changed."""
    try:
        plan = plan_join([Path(f) for f in a.epub])
    except (JoinError, EpubError, OSError) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    out = unique_path(plan.parts[0].path.with_name(joined_name(plan, a.join_title)))
    report = join_books(plan, out, a.join_title)
    print(report.text, file=sys.stderr if report.failed else sys.stdout)
    return 1 if report.failed else 0


def library_command(a: argparse.Namespace) -> int:
    """sift library: forget the saved folder, or set it, then browse it; cleaning and the rest happen in the app."""
    from sift.tui.library import LibraryApp  # imported here: the UI and font tools are slow to load

    if a.forget_dir:
        failed = forget_library()
        print(failed or "Forgot the saved library folder.", file=sys.stderr if failed else sys.stdout)
        return 1 if failed else 0
    folder = get_library()
    if a.dir:
        folder, problem = set_library(Path(a.dir))
        if problem:
            print(f"warning: {problem}", file=sys.stderr)  # it still opens; it just won't be remembered
    app = LibraryApp(folder, options=ScanOptions.from_args(a))
    try:
        app.run()
    finally:
        unregister(app._presence)  # in case the app ended without unmounting
    leave_if_abandoned(app)
    return 0


def cache_command(a: argparse.Namespace) -> int:
    """sift cache clear: delete every saved scan."""
    print(f"Deleted {plural(clear_cache(), 'saved scan')}.")
    return 0


def _missing(paths: list[str]) -> str:
    missing = [f for f in paths if not Path(f).expanduser().is_file()]
    return f"File not found: {', '.join(missing)}" if missing else ""


def usage_problem(a: argparse.Namespace) -> str:
    """What is wrong with this command line ('' if nothing). Checked before any book is read."""
    rules = getattr(a, "rules", None)
    if rules and not Path(rules).expanduser().is_file():
        return f"Rules file not found: {rules}"
    update = getattr(a, "update", None)
    if update and not Path(update).expanduser().exists():
        return f"File not found: {update}"
    fixes = getattr(a, "fixes", None)
    if fixes and len(getattr(a, "epub", ())) > 1:
        return "--fixes takes one book."
    if fixes and not Path(fixes).expanduser().is_file():
        return f"File not found: {fixes}"
    match a.command:
        case "library":
            if a.forget_dir and a.dir:
                return "--forget takes no folder."
            if a.dir and not Path(a.dir).expanduser().is_dir():
                return f"Not a folder: {Path(a.dir).expanduser()}"
        case "clean":
            if len(a.epub) > 1 and not a.auto:
                return "To clean several files at once, add --auto (no review screen)."
            if a.update and len(a.epub) != 1:
                return "--update takes one newer download to clean, like: sift new.epub --update old.fixed.epub"
            if (a.skip or a.include or a.to_reader) and not a.auto:
                return "--skip, --include and --to-reader need --auto."
            if a.format and not a.auto:
                return "--format needs --auto (without it, you choose the format after the review)."
            if a.output and len(a.epub) > 1 and not names_a_folder(a.output):
                return f"-o names one file, but {len(a.epub)} books were given: use a folder ending in /"
            return _missing(a.epub)
        case "report":
            if a.examples is not None and not a.context:
                return "--examples needs --context."
            return _missing([a.book])
        case "split":
            if not a.split.strip():
                return 'sift split needs ranges, like "1-500, 501-" or "every 500"'
            return _missing([a.book])
        case "join":
            if len(a.epub) < 2:
                return "sift join needs at least two books, like: sift join part1.epub part2.epub"
            return _missing(a.epub)
        case "meta" | "chapters" | "text" | "rules":
            return _missing([a.book])
        case "fonts":
            if a.kobo_fonts and a.fonts:
                return "sift fonts --list takes no font files."
            if not a.kobo_fonts and not a.fonts:
                return "sift fonts needs font files, folders or .zip downloads (or --list)."
    return ""


def unknown_theme(name: str) -> str:
    """Use theme name for this run. Returns the problem if there is no such theme ('' if fine)."""
    from sift.tui import theme  # imported here: loading the UI is slow

    if name not in theme.available_themes()[0]:
        return f'Unknown theme "{name}". Run sift themes to see them all.'
    theme.OVERRIDE = name
    return ""


def main(argv: Optional[list[str]] = None) -> int:
    """Run the tool. Returns the process exit code."""
    a = parse(sys.argv[1:] if argv is None else argv)
    problem = usage_problem(a) or (unknown_theme(a.theme) if getattr(a, "theme", None) else "")
    if problem:
        print(problem, file=sys.stderr)
        return 2
    if warning := settings_problem():
        print(f"warning: {warning}", file=sys.stderr)
    match a.command:
        case "library":
            return library_command(a)
        case "clean":
            return auto_many(a) if a.auto else clean_one(Path(a.epub[0]), a)
        case "report":
            return report_command(a)
        case "meta":
            return edit_one(Path(a.book), a)
        case "chapters":
            return list_chapters(Path(a.book))
        case "text":
            return print_text(Path(a.book))
        case "split":
            return split_one(Path(a.book), a)
        case "join":
            return join_command(a)
        case "rules":
            return test_rules_command(Path(a.book), a)
        case "fonts":
            return list_kobo_fonts() if a.kobo_fonts else fonts_command(a)
        case "themes":
            return list_themes()
    return cache_command(a)
