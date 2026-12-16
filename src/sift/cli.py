"""Command-line entry point: `sift book.epub` cleans one file, plain `sift` opens the
library browser. Other options edit metadata, split volumes, install fonts or test rules."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Optional

from rich.console import Console
from rich.markup import escape
from rich.progress import Progress, TaskID

from sift import __version__, session
from sift.clean.cache import clear_cache
from sift.clean.issues import IssueGroup
from sift.clean.rules import book_paragraphs, load_rules, report, rules_file
from sift.common.config import default_ignore_file
from sift.common.errors import EpubError
from sift.common.filenames import fmt_of, unique_path
from sift.common.textutil import normalize_lang, plural
from sift.device.reader import eject, find_kobo
from sift.epub.book import EpubBook
from sift.epub.join import JoinError, plan_join
from sift.epub.metadata import MetadataError, apply_metadata, parse_assignments, read_metadata, with_changes
from sift.epub.split import DEFAULT_PATTERN, SplitError, plan_volumes, read_contents, volume_names, write_volumes
from sift.epub.writer import output_path, write_epub
from sift.files.locks import unregister
from sift.files.settings import forget_library, get_library, load_defaults, set_library

if TYPE_CHECKING:
    from sift.tui.base import SiftApp
from sift.session import (
    Report,
    Scanned,
    ScanOptions,
    apply_and_write,
    backup,
    join_books,
    joined_name,
    log_path,
    send_to_reader,
    summary,
    write_change_log,
    write_log,
)

# The modes a run can be in. Each picks what Sift does, so two of them at once is a mistake.
MODES = {
    "auto": "--auto",
    "report_only": "--report-only",
    "meta": "--meta",
    "set": "--set",
    "chapters": "--chapters",
    "split": "--split",
    "join": "--join",
    "test_rules": "--test-rules",
    "fonts": "--fonts",
    "kobo_fonts": "--kobo-fonts",
    "themes": "--themes",
    "clear_cache": "--clear-cache",
    "forget_dir": "--forget-dir",
    "dir": "--dir",
}
NO_BOOK = ("fonts", "kobo_fonts", "themes", "clear_cache", "forget_dir", "dir")  # these don't take book files


def non_negative(text: str) -> int:
    """argparse type: a whole number, 0 or more."""
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a whole number: {text}") from None
    if value < 0:
        raise argparse.ArgumentTypeError("must be 0 or more")
    return value


def build_parser() -> argparse.ArgumentParser:
    """Command-line options."""
    ap = argparse.ArgumentParser(
        prog="sift",
        description="Scan, review and fix EPUB files in a terminal UI. Run without a file to browse your library.",
    )
    ap.add_argument("epub", nargs="*", help="books to clean (leave out to open the library browser)")
    ap.add_argument(
        "--auto",
        action="store_true",
        help="clean without the review screen, using the default fixes (several files ok)",
    )
    ap.add_argument(
        "--format",
        choices=["epub", "kepub"],
        help="output format for --auto (default: your setting, else the book's own)",
    )
    ap.add_argument(
        "--skip",
        action="append",
        metavar="CHECK[:GROUP]",
        help="with --auto: leave out these fixes, e.g. --skip 'repeat:was was' (--context shows the names)",
    )
    ap.add_argument(
        "--to-reader",
        "--to-kobo",
        dest="to_reader",
        action="store_true",
        help="with --auto: copy the cleaned books to the connected e-reader (or your send folder); "
        "with --fonts: install them on the Kobo",
    )
    ap.add_argument("--dir", help="set the library folder and open the browser")
    ap.add_argument("--version", action="version", version=f"sift {__version__}")
    ap.add_argument("--forget-dir", action="store_true", help="forget the saved library folder")
    ap.add_argument("--meta", action="store_true", help="edit the book's metadata only (opens a form)")
    ap.add_argument(
        "--set",
        action="append",
        metavar="FIELD=VALUE",
        help="set metadata without the form, e.g. --set title='My Book' --set 'authors=A & B' (repeatable)",
    )
    ap.add_argument("--chapters", action="store_true", help="list the book's chapters and their numbers")
    ap.add_argument(
        "--split",
        metavar="RANGES",
        help='split into volumes, e.g. --split "1-500, 501-1000, 1001-" or --split "every 500"',
    )
    ap.add_argument(
        "--split-title", default=DEFAULT_PATTERN, help=f'volume title pattern (default "{DEFAULT_PATTERN}")'
    )
    ap.add_argument(
        "--join", action="store_true", help="join the books given (parts of one story) into one, in chapter order"
    )
    ap.add_argument(
        "--join-title", metavar="TITLE", help="title of the joined book (default: the series or first title)"
    )
    ap.add_argument(
        "-o", "--output", help="output file for one book, or a folder ending in / (default: <name>.fixed.epub)"
    )
    ap.add_argument("--lang", help="BCP-47 language (default: the book's dc:language, else en-US)")
    ap.add_argument("--no-spelling", action="store_true")
    ap.add_argument("--grammar", action="store_true", help="enable LanguageTool (local Java server by default)")
    ap.add_argument("--lt-remote", help="URL of your own LanguageTool server")
    ap.add_argument("--lt-public", action="store_true", help="use public API (rate limited; small books only)")
    ap.add_argument("--lt-spelling", action="store_true", help="keep LanguageTool spelling (TYPOS) matches")
    ap.add_argument("--ignore-words", help=f"word list to never flag (default: {default_ignore_file()})")
    ap.add_argument(
        "--spell-freq-ignore",
        type=non_negative,
        help="skip unknown words seen N+ times with no close correction (0=off; default 5)",
    )
    fonts = ap.add_argument_group("fonts for your Kobo")
    fonts.add_argument("--fonts", nargs="+", metavar="PATH", help="font files, folders or .zip downloads to check")
    fonts.add_argument("--out", metavar="DIR", help="with --fonts: write the Kobo-ready files to DIR instead")
    fonts.add_argument("--no-kobo-fix", action="store_true", help="with --fonts: copy fonts without the Kobo fix")
    fonts.add_argument("--kobo-fonts", action="store_true", help="list the fonts installed on the connected Kobo")
    ap.add_argument("--theme", help="colour theme for this run (see --themes; Settings saves one for good)")
    ap.add_argument("--themes", action="store_true", help="list colour themes, and check your themes.toml")
    ap.add_argument("--rules", metavar="FILE", help="use this rules file instead of ~/.config/sift/rules.toml")
    ap.add_argument("--no-rules", action="store_true", help="don't use your find-and-replace rules")
    ap.add_argument("--test-rules", action="store_true", help="show what your rules would change in a book")
    ap.add_argument("--no-cache", action="store_true", help="scan again even if this book was scanned before")
    ap.add_argument(
        "--update",
        metavar="CLEANED",
        help="the book is a newer download of CLEANED: repeat its fixes, review only new text",
    )
    ap.add_argument("--clear-cache", action="store_true", help="delete all saved scans")
    ap.add_argument("--report-only", action="store_true", help="print grouped report and exit")
    ap.add_argument(
        "--context",
        action="store_true",
        help="with --report-only: show each check's name and examples from the book",
    )
    ap.add_argument("--examples", type=non_negative, metavar="N", help="with --context: examples per group (default 3)")
    return ap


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
    Progress and notes go to stderr, so `--report-only > report.txt` holds only the report."""
    with RichProgress() as progress:
        s = session.scan_book(src, ScanOptions.from_args(a), progress)
    for note in s.notes:
        print(note.text, file=sys.stderr)
    print(s.stats())
    return s


def print_report(book: EpubBook, sections: dict[str, list[IssueGroup]], examples: Optional[int] = None) -> None:
    """Print the grouped issues (used by --report-only); examples adds lines from the book."""
    for name, gs in sections.items():
        print(f"\n== {name} ==")
        for g in gs:
            sel = sum(i.ticked for i in g.issues)
            mark = "x" if sel == len(g.issues) else "-" if sel else " "
            name = f"({g.checker.id}) " if examples is not None else ""
            print(f"  [{mark}] {name}{g.checker.title}: {g.key} - {g.stats(book)}")
            for i in g.issues[: examples or 0]:
                print(f"        {i.para.doc.short}: {i.snippet()}")


def clean_one(src: Path, a: argparse.Namespace) -> int:
    """Single-file mode: scan and review in the app, then write <name>.fixed.epub next to it."""
    from sift.tui.app import FixerApp  # imported here: the UI and font tools are slow to load

    if not src.is_file():
        print(f"File not found: {src}", file=sys.stderr)
        return 2
    if a.report_only:
        try:
            s = scan_book(src, a)
        except EpubError as e:
            print(f"Error: {e}", file=sys.stderr)
            return 1
        print_report(s.book, s.sections, (3 if a.examples is None else a.examples) if a.context else None)
        markup = session.pending_markup(s, s.ticked_ids())
        if markup:  # what is left once the ticked fixes are in
            print(f"\n== Page structure (fixed only when chosen at the end) ==\n{markup}")
        return 0
    app = FixerApp(src=src, options=ScanOptions.from_args(a))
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
        outcome = apply_and_write(s, r.choice, out)
    except (EpubError, MetadataError, OSError) as e:
        print(f"Error writing output: {e}", file=sys.stderr)
        return 1
    warning = write_log(log_path(out), outcome)
    if warning:
        print(warning, file=sys.stderr)
    print(f"{summary(outcome)}, skipped {len(outcome.skipped)}. Wrote {out} via {outcome.how}.")
    if s.send_copy:
        say(send_to_reader(out))
    return 0


def edit_one(src: Path, a: argparse.Namespace) -> int:
    """Metadata only: `--set FIELD=VALUE` or the `--meta` form. Writes <name>.fixed.epub."""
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
    warning = write_change_log(log_path(out), {"metadata": changes})
    if warning:  # the book itself is written
        print(warning, file=sys.stderr)
    print("\n".join(f"  {c}" for c in changes))
    print(f"Wrote {out}.")
    return 0


def auto_one(src: Path, a: argparse.Namespace, finals: list[Path]) -> int:
    """--auto: clean one file with the default fixes, no review. Writes <name>.fixed.epub.
    Adds the book to finals (what --to-reader copies)."""
    d = load_defaults()
    fmt = a.format or (d.format if d.format != "ask" else fmt_of(src))  # "ask": keep the source's format
    try:
        s = scan_book(src, a)
        choice, unused = session.auto_choice(s, fmt, d.repair_markup, a.skip or [])
        for pattern in unused:
            print(f"warning: --skip {pattern} matched nothing in {src.name}", file=sys.stderr)
        if choice is None:
            print(f"{src.name}: nothing to fix.")
            finals.append(src)
            return 0
        to_folder = a.output and (a.output.endswith(("/", "\\")) or Path(a.output).expanduser().is_dir())
        out = output_path(src, a.output if a.output and (len(a.epub) == 1 or to_folder) else None, fmt)
        show_backup(backup(out))
        outcome = apply_and_write(s, choice, out)
    except (EpubError, MetadataError, OSError) as e:
        print(f"Error with {src.name}: {e}", file=sys.stderr)
        return 1
    warning = write_log(log_path(out), outcome)
    if warning:
        print(warning, file=sys.stderr)
    print(f"{summary(outcome)}. Wrote {out} via {outcome.how}.")
    finals.append(out)
    return 0


def auto_many(a: argparse.Namespace) -> int:
    """--auto on every file, then --to-reader copies what came out and ejects the reader once."""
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
    """--fonts: report each family; with --to-kobo or --out, prepare and copy them."""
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
    """--kobo-fonts: the font families on the connected Kobo."""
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
    """--themes: every theme name, the current one marked, and problems in themes.toml."""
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
    """--test-rules: what each rule would change in a book (nothing is written)."""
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
    return 1 if problems else 0


def list_chapters(src: Path) -> int:
    """--chapters: print each chapter's number and title, to help choose split ranges."""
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


def split_one(src: Path, a: argparse.Namespace) -> int:
    """--split: write the volumes next to the book. The book itself is not changed."""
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


def run_library(a: argparse.Namespace) -> int:
    """Browse the library folder; cleaning, batches and everything else happen inside the app."""
    from sift.tui.library import LibraryApp  # imported here: the UI and font tools are slow to load

    folder = get_library()
    if a.dir:
        if not Path(a.dir).expanduser().is_dir():
            print(f"Not a folder: {Path(a.dir).expanduser()}", file=sys.stderr)
            return 2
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


def conflicts(a: argparse.Namespace) -> str:
    """What is wrong with this mix of modes ('' if nothing): Sift does one thing per run."""
    given = [flag for name, flag in MODES.items() if getattr(a, name) not in (None, False, [], "")]
    if set(given) == {"--meta", "--set"}:
        given = ["--set"]  # --set fills in the form's fields without opening it
    if len(given) > 1:
        return f"{' and '.join(given)} can't be combined: pick one."
    if given and a.epub and any(getattr(a, n) not in (None, False, []) for n in NO_BOOK):
        return f"{given[0]} doesn't take book files."
    return ""


def join_command(a: argparse.Namespace) -> int:
    """--join: write one book from the parts, next to the first one. The parts are not changed."""
    try:
        plan = plan_join([Path(f) for f in a.epub])
    except (JoinError, EpubError, OSError) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    out = unique_path(plan.parts[0].path.with_name(joined_name(plan, a.join_title)))
    report = join_books(plan, out, a.join_title)
    print(report.text, file=sys.stderr if report.failed else sys.stdout)
    return 1 if report.failed else 0


def usage_problem(a: argparse.Namespace) -> str:
    """What is wrong with these options for a book run ('' if nothing). Checked before anything is read."""
    if a.rules and not Path(a.rules).expanduser().is_file():
        return f"Rules file not found: {a.rules}"
    if a.join:
        if len(a.epub) < 2:
            return "--join needs at least two books, like: sift --join part1.epub part2.epub"
        missing = [f for f in a.epub if not Path(f).is_file()]
        return f"File not found: {', '.join(missing)}" if missing else ""
    if len(a.epub) > 1 and not a.auto:
        return "To clean several files at once, add --auto (no review screen)."
    if a.update and (len(a.epub) != 1 or a.meta or a.set or a.chapters or a.split or a.test_rules):
        return "--update takes one newer download to clean, like: sift new.epub --update old.fixed.epub"
    if a.update and not Path(a.update).expanduser().exists():
        return f"File not found: {a.update}"
    if (a.skip or a.to_reader) and not a.auto:
        return "--skip and --to-reader need --auto (or --to-kobo with --fonts)."
    if (a.context or a.examples is not None) and not a.report_only:
        return "--context and --examples need --report-only."
    if a.examples is not None and not a.context:
        return "--examples needs --context."
    if a.auto:
        if not a.epub:
            return "--auto needs book files. In the library browser, mark books and press b."
        missing = [f for f in a.epub if not Path(f).is_file()]
        return f"File not found: {', '.join(missing)}" if missing else ""
    if a.epub:
        src = Path(a.epub[0])
        if a.split is not None and not a.split.strip():
            return '--split needs ranges, like --split "1-500, 501-" or --split "every 500"'
        if (a.chapters or a.split or a.test_rules) and not src.is_file():
            return f"File not found: {src}"
        return ""
    if a.meta or a.set or a.chapters or a.split:
        return "That option needs a book file. In the library browser use m (metadata) or v (split)."
    return ""


def main(argv: Optional[list[str]] = None) -> int:
    """Run the tool. Returns the process exit code."""
    a = build_parser().parse_args(argv)
    problem = conflicts(a)
    if problem:
        print(problem, file=sys.stderr)
        return 2
    if a.forget_dir:
        failed = forget_library()
        print(failed or "Forgot the saved library folder.", file=sys.stderr if failed else sys.stdout)
        return 1 if failed else 0
    if a.clear_cache:
        print(f"Deleted {plural(clear_cache(), 'saved scan')}.")
        return 0
    if a.themes:
        return list_themes()
    if a.kobo_fonts:
        return list_kobo_fonts()
    if a.fonts:
        return fonts_command(a)
    if a.theme:
        from sift.tui import theme  # imported here: loading the UI is slow

        names, _ = theme.available_themes()
        if a.theme not in names:
            print(f'Unknown theme "{a.theme}". Run sift --themes to see them all.', file=sys.stderr)
            return 2
        theme.OVERRIDE = a.theme
    problem = usage_problem(a)
    if problem:
        print(problem, file=sys.stderr)
        return 2
    if a.join:
        return join_command(a)
    if a.auto:
        return auto_many(a)
    if a.epub:
        src = Path(a.epub[0])
        if a.chapters:
            return list_chapters(src)
        if a.test_rules:
            return test_rules_command(src, a)
        if a.split:
            return split_one(src, a)
        if a.meta or a.set:
            return edit_one(src, a)
        return clean_one(src, a)
    return run_library(a)
