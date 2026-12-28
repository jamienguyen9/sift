"""The command line: one subcommand per kind of run, the `sift BOOK` shortcut, hints for removed flags."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import NoReturn

from sift import __version__
from sift.common.config import default_ignore_file
from sift.epub.split import DEFAULT_PATTERN

COMMANDS = (
    "library",
    "clean",
    "report",
    "meta",
    "chapters",
    "text",
    "split",
    "join",
    "rules",
    "fonts",
    "themes",
    "cache",
)
TOP_LEVEL = ("-h", "--help", "--version")

# Flags from before 1.0 and what replaced them: used, they fail with this hint instead of a bare usage error.
OLD_FLAGS = {
    "--auto": "sift clean --auto BOOK...",
    "--report-only": "sift report BOOK",
    "--context": "sift report BOOK --context",
    "--examples": "sift report BOOK --context --examples N",
    "--meta": "sift meta BOOK",
    "--set": "sift meta BOOK --set FIELD=VALUE",
    "--chapters": "sift chapters BOOK",
    "--split": "sift split BOOK RANGES",
    "--split-title": "sift split BOOK RANGES --title PATTERN",
    "--join": "sift join BOOK BOOK...",
    "--join-title": "sift join BOOK BOOK... --title TITLE",
    "--test-rules": "sift rules BOOK",
    "--fonts": "sift fonts PATH...",
    "--kobo-fonts": "sift fonts --list",
    "--themes": "sift themes",
    "--clear-cache": "sift cache clear",
    "--dir": "sift library DIR",
    "--forget-dir": "sift library --forget",
    "--to-kobo": "--to-reader",
}
UNRECOGNIZED = "unrecognized arguments: "


class Parser(argparse.ArgumentParser):
    """An argument parser that names the replacement of a flag removed at 1.0."""

    def error(self, message: str) -> NoReturn:
        if message.startswith(UNRECOGNIZED):
            for arg in message[len(UNRECOGNIZED) :].split():
                self.hint(arg)
        super().error(message)

    def hint(self, arg: str) -> None:
        """Stop with the replacement if arg is a removed flag (`--split` or `--split=...`)."""
        flag = arg.split("=", 1)[0]
        if flag in OLD_FLAGS:
            self.exit(2, f"{flag} is now: {OLD_FLAGS[flag]}\n")


def non_negative(text: str) -> int:
    """argparse type: a whole number, 0 or more."""
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a whole number: {text}") from None
    if value < 0:
        raise argparse.ArgumentTypeError("must be 0 or more")
    return value


def with_command(argv: list[str]) -> list[str]:
    """argv with its command: `sift BOOK` cleans, `sift` (with options or nothing) opens the library.
    One argument that is a file is a book too: the launcher passes EPUBs matched by type, not name."""
    if argv and (argv[0] in COMMANDS or argv[0] in TOP_LEVEL):
        return argv
    if any(arg.casefold().endswith(".epub") for arg in argv) or (len(argv) == 1 and Path(argv[0]).is_file()):
        return ["clean", *argv]
    return ["library", *argv]


def _scan_options(p: Parser) -> None:
    """Options for the commands that scan a book (clean, report, library)."""
    g = p.add_argument_group("scanning")
    g.add_argument("--lang", help="BCP-47 language (default: the book's dc:language, else en-US)")
    g.add_argument("--no-spelling", action="store_true", help="don't check spelling")
    g.add_argument("--grammar", action="store_true", help="enable LanguageTool (local Java server by default)")
    g.add_argument("--lt-remote", help="URL of your own LanguageTool server")
    g.add_argument("--lt-public", action="store_true", help="use public API (rate limited; small books only)")
    g.add_argument("--lt-spelling", action="store_true", help="keep LanguageTool spelling (TYPOS) matches")
    g.add_argument("--ignore-words", help=f"word list to never flag (default: {default_ignore_file()})")
    g.add_argument(
        "--spell-freq-ignore",
        type=non_negative,
        help="skip unknown words seen N+ times with no close correction (0=off; default 5)",
    )
    g.add_argument("--rules", metavar="FILE", help="use this rules file instead of ~/.config/sift/rules.toml")
    g.add_argument("--no-rules", action="store_true", help="don't use your find-and-replace rules")
    g.add_argument("--no-cache", action="store_true", help="scan again even if this book was scanned before")


def _theme(p: Parser) -> None:
    p.add_argument("--theme", help="colour theme for this run (see sift themes; Settings saves one for good)")


def _fixes(p: Parser) -> None:
    p.add_argument("--fixes", metavar="LIST", help="a proofreading fix list for this book (IDs from sift text)")


def _update(p: Parser) -> None:
    p.add_argument(
        "--update",
        metavar="CLEANED",
        help="the book is a newer download of CLEANED: repeat its fixes, review only new text",
    )


def build_parser() -> Parser:
    """The command line: every command and its options."""
    ap = Parser(
        prog="sift",
        description="Scan, review and fix EPUB files. `sift` opens your library, `sift BOOK` cleans a book.",
        allow_abbrev=False,
    )
    ap.add_argument("--version", action="version", version=f"sift {__version__}")
    sub = ap.add_subparsers(dest="command", required=True, metavar="COMMAND", parser_class=Parser)

    def command(name: str, help: str) -> Parser:
        return sub.add_parser(name, help=help, description=help[:1].upper() + help[1:] + ".", allow_abbrev=False)

    p = command("library", "browse your library (the default when no book is given)")
    p.add_argument("dir", nargs="?", metavar="DIR", help="set the library folder (remembered) and open it")
    p.add_argument("--forget", dest="forget_dir", action="store_true", help="forget the saved library folder")
    _theme(p)
    _scan_options(p)

    p = command("clean", "review and clean books (the default for `sift BOOK`)")
    p.add_argument("epub", nargs="+", metavar="BOOK", help="the book to clean (several with --auto)")
    p.add_argument("--auto", action="store_true", help="clean without the review screen, using the default fixes")
    p.add_argument(
        "--format",
        choices=["epub", "kepub"],
        help="output format for --auto (default: your setting, else the book's own)",
    )
    p.add_argument(
        "--skip",
        action="append",
        metavar="CHECK[:GROUP]",
        help="with --auto: leave out these fixes, e.g. --skip 'repeat:was was' (sift report BOOK --context "
        "shows the names)",
    )
    p.add_argument(
        "--include",
        action="append",
        metavar="CHECK[:GROUP]",
        help="with --auto: also apply these fixes, even ones that are not ticked, e.g. --include dash_style "
        "(--skip wins)",
    )
    p.add_argument(
        "--to-reader",
        action="store_true",
        help="with --auto: copy the cleaned books to the connected e-reader (or your send folder)",
    )
    p.add_argument(
        "-o", "--output", help="output file for one book, or a folder ending in / (default: <name>.fixed.epub)"
    )
    _fixes(p)
    _update(p)
    _theme(p)
    _scan_options(p)

    p = command("report", "print what a scan finds, change nothing")
    p.add_argument("book", metavar="BOOK")
    p.add_argument("--context", action="store_true", help="show each check's name and examples from the book")
    p.add_argument("--examples", type=non_negative, metavar="N", help="with --context: examples per group (default 3)")
    _fixes(p)
    _update(p)
    _scan_options(p)

    p = command("meta", "edit a book's metadata (opens a form, or no form with --set)")
    p.add_argument("book", metavar="BOOK")
    p.add_argument(
        "--set",
        action="append",
        metavar="FIELD=VALUE",
        help="set metadata without the form, e.g. --set title='My Book' --set 'authors=A & B' (repeatable)",
    )
    p.add_argument("-o", "--output", help="output file, or a folder ending in / (default: <name>.fixed.epub)")
    _theme(p)

    p = command("chapters", "list a book's chapters and their numbers")
    p.add_argument("book", metavar="BOOK")

    p = command("text", "print each paragraph with its ID, for a proofreading fix list")
    p.add_argument("book", metavar="BOOK")

    p = command("split", "split a book into volumes")
    p.add_argument("book", metavar="BOOK")
    p.add_argument("split", metavar="RANGES", help='chapter ranges, e.g. "1-500, 501-1000, 1001-" or "every 500"')
    p.add_argument(
        "--title",
        dest="split_title",
        default=DEFAULT_PATTERN,
        help=f'volume title pattern (default "{DEFAULT_PATTERN}")',
    )

    p = command("join", "join the parts of one story into one book, in chapter order")
    p.add_argument("epub", nargs="+", metavar="BOOK")
    p.add_argument("--title", dest="join_title", help="title of the joined book (default: the series or first title)")

    p = command("rules", "show what your rules.toml would change in a book")
    p.add_argument("book", metavar="BOOK")
    p.add_argument("--rules", metavar="FILE", help="use this rules file instead of ~/.config/sift/rules.toml")
    p.add_argument("--lang", help="BCP-47 language (default: the book's dc:language)")

    p = command("fonts", "check fonts and install them on your Kobo")
    p.add_argument("fonts", nargs="*", metavar="PATH", help="font files, folders or .zip downloads")
    p.add_argument("--list", dest="kobo_fonts", action="store_true", help="list the fonts on the connected Kobo")
    where = p.add_mutually_exclusive_group()
    where.add_argument("--to-kobo", dest="to_reader", action="store_true", help="install them on the Kobo")
    where.add_argument("--out", metavar="DIR", help="write the Kobo-ready files to DIR instead")
    p.add_argument("--no-kobo-fix", action="store_true", help="copy fonts without the Kobo fix")

    command("themes", "list colour themes, and check your themes.toml")

    p = command("cache", "manage saved scans")
    p.add_argument("action", choices=["clear"], help="clear: delete all saved scans")
    return ap


POSITIONALS = ("epub", "book", "dir", "fonts", "split")


def parse(argv: list[str]) -> argparse.Namespace:
    """Parse a command line (without the program name)."""
    parser, full = build_parser(), with_command(argv)
    a = parser.parse_args(full)
    for name in POSITIONALS:  # argparse reads an unknown `--split=every 500` (with a space) as a positional
        value = getattr(a, name, None)
        for arg in value if isinstance(value, list) else [value] if value else []:
            parser.hint(arg)
    if a.command == "library" and a.dir and full[0] != argv[0]:  # only `sift library DIR` changes the saved folder
        parser.exit(2, f"Not an EPUB file: {a.dir} (to use a folder as your library: sift library DIR)\n")
    return a
