"""Library browser: pick the books folder, list its EPUBs, and clean, edit, split or send one."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Optional

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.timer import Timer
from textual.widgets import DataTable, Footer, Input, Static

from sift.common.errors import EpubError
from sift.common.filenames import fmt_of, shown_name, with_format
from sift.common.textutil import plural
from sift.device.reader import Reader
from sift.epub.book import EpubBook
from sift.epub.join import JoinError, JoinPlan, plan_join
from sift.epub.metadata import BookMeta, read_metadata
from sift.epub.split import Contents, read_contents
from sift.files.library import OLD_DIR, SORTS, BookFile, file_stamp, list_books, matches, sort_books
from sift.files.locks import HEARTBEAT, heartbeat, others, register, unregister
from sift.files.rename import RenameError, rename_book
from sift.files.settings import Defaults, get_setting, load_defaults, save_defaults, set_library, set_setting
from sift.session import (
    BatchRequest,
    BringRequest,
    Cancelled,
    Progress,
    Report,
    ReviewResult,
    Scanned,
    ScanOptions,
    bring_in,
    downloads_folder,
    find_downloads,
    find_send_target,
    join_in_library,
    run_batch,
    save_metadata_in_library,
    save_review,
    scan_book,
    send_books,
    split_in_library,
    write_in_library,
)
from sift.tui.base import SiftApp
from sift.tui.batch import BatchScreen, ReportScreen
from sift.tui.downloads import DownloadsScreen
from sift.tui.fonts import FontsScreen
from sift.tui.help import show_help
from sift.tui.join import JoinScreen
from sift.tui.metadata import MetadataScreen
from sift.tui.paths import PathScreen, PathSuggester, home_short  # noqa: F401 (PathScreen used by tests too)
from sift.tui.progress import Failed, WorkScreen
from sift.tui.rename import RenameScreen
from sift.tui.review import ReviewScreen
from sift.tui.rules import RulesScreen
from sift.tui.send import SendChoice, SendScreen
from sift.tui.settings import SettingsScreen
from sift.tui.split import SplitPlan, SplitScreen
from sift.tui.theme import setup_theme
from sift.tui.widgets import AppHeader

FIXED = [("Format", 6), ("Size", 8), ("Modified", 10), ("Status", 8)]  # (heading, width)
FIXED_SPACE = 1 + sum(w for _, w in FIXED) + (len(FIXED) + 4) * 2 + 8  # mark, cell padding, border, margins


def columns(width: int) -> list[tuple[str, int]]:
    """Column headings and widths for a terminal width: title, author and series share the rest."""
    free = max(width - FIXED_SPACE, 30)
    title = free // 2
    return [("", 1), ("Title", title), ("Author", (free - title) // 2), ("Series", (free - title) // 2), *FIXED]


BIG_LIBRARY = 300  # books; above this the list redraws after a pause, not on every key
REDRAW_DELAY = 0.2  # seconds
MARK = "\u2713"  # check mark shown in the first column of marked books


class BookTable(DataTable):
    """The book list; Enter cleans the highlighted book (shown in the footer)."""

    BINDINGS = [Binding("enter", "select_cursor", "Clean", tooltip="review and clean the highlighted book")]

    def check_action(self, action: str, parameters: tuple) -> Optional[bool]:
        """Enter only cleans while the list is showing: under a dialog the footer must not offer it."""
        if action == "select_cursor" and self.app.screen is not self.screen:
            return False
        return super().check_action(action, parameters)


class SearchBox(Input):
    """Filter box under the list. Esc clears it, Enter goes back to the list."""

    BINDINGS = [Binding("escape", "app.clear_search", "Clear search")]


GUIDE = (
    "Your books, with title, author and series. Cleaning a book puts the cleaned copy\n"
    "here and moves the original into old/, so nothing is ever lost.\n"
    "Mark books with space, then b, k, n or j work on all the marked ones.\n"
    "i brings in new downloads: newer ones replace their book, cleaned like last time."
)

# Library keys only work while the library itself is showing (not under the review screen)
LIBRARY_ACTIONS = {
    "mark", "mark_all", "batch", "edit_metadata", "split", "join", "bring_in", "update", "send", "rename", "search", "fonts",
    "rules", "sort", "settings", "change_folder", "refresh", "quit_app", "help",
}  # fmt: skip


class LibraryApp(SiftApp[None]):
    """The library browser: clean, edit, split, send and rename books, all inside one app."""

    CSS = """
    #books { height: 1fr; margin: 0 1; }
    #empty { height: auto; padding: 1 2; color: $text-muted; }
    #search { display: none; }
    #search.shown { display: block; }
    """
    BINDINGS = [
        Binding("space", "mark", "Mark", tooltip="mark or unmark; b, k, n and j then work on the marked books"),
        Binding("a", "mark_all", "Mark all", show=False, tooltip="mark every book shown (again: clear)"),
        Binding("b", "batch", "Clean marked", tooltip="clean the marked books with the default fixes, no review"),
        Binding("m", "edit_metadata", "Metadata", tooltip="title, authors, series, cover..."),
        Binding("v", "split", "Split", show=False, tooltip="split a huge book into volumes by chapter ranges"),
        Binding("j", "join", "Join", show=False, tooltip="join the marked books (parts of one story) into one"),
        Binding("i", "bring_in", "Downloads", show=False, tooltip="bring in the books in your downloads folder"),
        Binding(
            "d", "update", "Update", show=False, tooltip="clean a newer download like this book; review only new text"
        ),
        Binding("k", "send", "Send", tooltip="copy the marked (or highlighted) books to your e-reader"),
        Binding("n", "rename", "Rename", show=False, tooltip="rename files from their metadata"),
        Binding("f", "fonts", "Fonts", show=False, tooltip="install fonts on your Kobo"),
        Binding("u", "rules", "Rules", show=False, tooltip="your own find-and-replace fixes"),
        Binding("slash", "search", "Search", key_display="/", show=False, tooltip="title, author, series or file name"),
        Binding("o", "sort", "Sort", show=False, tooltip="title, author, series, newest or file name"),
        Binding("s", "settings", "Settings", tooltip="your defaults, theme and saved scans"),
        Binding("c", "change_folder", "Folder", show=False, tooltip="choose another books folder"),
        Binding("r", "refresh", "Refresh", show=False, tooltip="read the folder again"),
        Binding("question_mark", "help", "Help", key_display="?"),
        Binding("q", "quit_app", "Quit"),
    ]
    HELP_TITLE = "Library: keys"
    HELP = GUIDE

    def __init__(self, folder: Optional[Path], message: str = "", options: Optional[ScanOptions] = None) -> None:
        super().__init__()
        self.folder, self.message = folder, message
        self.options = options or ScanOptions()  # scan options from the command line
        self.marked: set[Path] = set()
        self.defaults = load_defaults()
        self.books: list[BookFile] = []
        self.count = ""
        self.sort = get_setting("library_sort", "title")
        if self.sort not in SORTS:
            self.sort = "title"
        self.busy = False  # a split or a copy to your reader is running
        self._presence: Optional[Path] = None  # this window's note for other Sift windows
        self._columns: list[tuple[str, int]] = []
        self._redraw: Optional[Timer] = None  # a pending show_books() while typing or resizing

    def compose(self) -> ComposeResult:
        yield AppHeader()
        yield BookTable(id="books", cursor_type="row", zebra_stripes=True, classes="section")
        yield Static("", id="empty")
        yield SearchBox(placeholder="Search title, author, series or file name", id="search")
        yield Footer(compact=True, show_command_palette=False)

    def on_mount(self) -> None:
        for problem in setup_theme(self):
            self.notify(problem, severity="warning", timeout=10)
        self.title = "Sift"
        if self.message:
            self.notify(self.message, timeout=8)
        if self.folder is None:
            self.push_screen(PathScreen(), self._folder_chosen)
        else:
            self.refresh_list()
            self.note_presence()
        self.set_interval(HEARTBEAT, lambda: heartbeat(self._presence))

    def note_presence(self) -> None:
        """Tell other Sift windows this folder is open here, and say if one already is."""
        unregister(self._presence)
        self._presence = register(self.folder) if self.folder is not None else None
        if self.folder is not None and others(self.folder, self._presence):
            self.notify(
                "Sift is also open on this folder in another window. That's fine: saves take turns, "
                "and a book the other window changed is never saved over.",
                timeout=12,
            )

    def on_unmount(self) -> None:
        unregister(self._presence)
        self._presence = None

    def check_action(self, action: str, parameters: tuple) -> Optional[bool]:
        """Library keys are off while another screen (like the review) is on top."""
        if action in LIBRARY_ACTIONS and self.screen is not self.screen_stack[0]:
            return False
        return True

    def action_help(self) -> None:
        """?: every key, with a short guide."""
        show_help(self.screen)

    # The list

    def refresh_list(self) -> None:
        """Reload the EPUB list from disk."""
        self.title = "Sift"
        try:
            self.books = list_books(self.folder) if self.folder else []
        except OSError as e:  # e.g. the drive with the library was unplugged
            self.books = []
            self.notify(f"Can't read {self.folder}: {e}. Press c to choose another folder.", severity="error")
        self.marked &= {b.path for b in self.books}  # forget books that are gone
        self.show_books()

    def show_books(self) -> None:
        """Fill the table from self.books, applying the search and sort order."""
        table = self.query_one(BookTable)
        current = self._selected()
        query = self.query_one(SearchBox).value
        shown = [b for b in sort_books(self.books, self.sort) if matches(b, query)]
        wanted = columns(self.size.width)
        if wanted != self._columns:  # first time, or the terminal was resized
            table.clear(columns=True)
            for label, width in wanted:
                table.add_column(label, width=width)
            self._columns = wanted
        table.clear()
        for b in shown:
            when = datetime.fromtimestamp(b.modified).strftime("%Y-%m-%d")
            status = "cleaned" if b.cleaned else ("" if b.meta else "unreadable")
            mark = MARK if b.path in self.marked else ""
            size = f"{b.size / 1_000_000:.1f} MB"
            fmt = fmt_of(b.path).upper()
            names = (Text(b.title), Text(b.authors), Text(b.series))  # titles like "[Bonus] ..." are not markup
            table.add_row(mark, *names, fmt, size, when, status, key=str(b.path))
        keys = [str(b.path) for b in shown]
        if current is not None and str(current) in keys:
            table.move_cursor(row=keys.index(str(current)))
        self.count = f"{len(shown)} of {len(self.books)} books" if query else f"{len(self.books)} books"
        if self.marked:
            self.count += f", {len(self.marked)} marked"
        self.show_header()
        if not self.books:
            empty = "No EPUB files in this folder. Press c to choose another folder."
        elif not shown:
            empty = "No books match your search. Press Esc to clear it."
        else:
            empty = ""
        box = self.query_one("#empty", Static)
        box.update(empty)
        box.display = bool(empty)

    def on_resize(self) -> None:
        if self.folder is not None and self._columns and columns(self.size.width) != self._columns:
            self.show_books_soon()

    def show_books_soon(self) -> None:
        """show_books(), but for big libraries only once typing or resizing pauses."""
        if self._redraw is not None:
            self._redraw.stop()
        if len(self.books) < BIG_LIBRARY:
            self._redraw = None
            self.show_books()
        else:  # redrawing thousands of rows takes a moment: don't do it on every key
            self._redraw = self.set_timer(REDRAW_DELAY, self.show_books)

    def show_header(self) -> None:
        """Folder in the header; count and sort order on the list's border, the file name below it."""
        path = self._selected()
        if self.folder is not None:
            self.query_one(AppHeader).set_context(f"{home_short(self.folder)}  ·  originals go to {OLD_DIR}/")
        table = self.query_one(BookTable)
        table.border_title = f"{self.count} · sorted by {self.sort}"
        table.border_subtitle = Text(shown_name(path)) if path else ""

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        self.show_header()

    def _folder_chosen(self, folder: Optional[Path]) -> None:
        if folder is None:
            if self.folder is None:
                self.exit(None)  # no folder at all: nothing to show
            return
        self.folder, problem = set_library(folder)
        if problem:
            self.notify(f"{problem}. Sift will ask for the folder again next time.", severity="warning", timeout=12)
        self.refresh_list()
        self.note_presence()
        self.query_one(BookTable).focus()

    def _selected(self) -> Optional[Path]:
        table = self.query_one(BookTable)
        if not table.row_count:
            return None
        key = table.coordinate_to_cell_key(table.cursor_coordinate).row_key.value
        return Path(key) if key else None

    def _target(self) -> Optional[Path]:
        """The highlighted book, unless the list is empty or a long job is still running."""
        if self.busy:
            self.notify("Still working on the last job. Please wait.", severity="warning")
            return None
        return self._selected()

    def _targets(self) -> list[Path]:
        """The marked books (in list order), or else the highlighted one."""
        current = self._target()
        if current is None:
            return []
        if not self.marked:
            return [current]
        return [b.path for b in sort_books(self.books, self.sort) if b.path in self.marked]

    # Marking

    def action_mark(self) -> None:
        """Space: mark or unmark the highlighted book, then move down."""
        path = self._selected()
        if path is None:
            return
        self.marked ^= {path}
        table = self.query_one(BookTable)
        row = table.cursor_row
        table.update_cell(str(path), table.ordered_columns[0].key, MARK if path in self.marked else "")
        table.move_cursor(row=row + 1)
        self.show_books_count()

    def action_mark_all(self) -> None:
        """a: mark every book shown (or clear the marks if all are marked)."""
        query = self.query_one(SearchBox).value
        shown = {b.path for b in self.books if matches(b, query)}
        self.marked = self.marked - shown if shown <= self.marked else self.marked | shown
        self.show_books()

    def show_books_count(self) -> None:
        query = self.query_one(SearchBox).value
        n = sum(matches(b, query) for b in self.books)
        self.count = f"{n} of {len(self.books)} books" if query else f"{len(self.books)} books"
        if self.marked:
            self.count += f", {len(self.marked)} marked"
        self.show_header()

    # Batch clean, rename, settings

    def action_batch(self) -> None:
        """b: clean the marked books (or the highlighted one) without reviewing each."""
        paths = self._targets()
        if not paths:
            return
        screen = BatchScreen(paths, self.defaults, find_send_target(self.defaults))
        self.push_screen(screen, self._start_batch)

    def _start_batch(self, req: Optional[BatchRequest]) -> None:
        if req is None:
            return
        job = WorkScreen(
            f"Cleaning {plural(len(req.paths), 'book')}",
            lambda progress: run_batch(req, self.options, progress, self.defaults),
            can_stop=True,
        )
        self.push_screen(job, self._batch_done)

    def _batch_done(self, result: Optional[tuple[str, list[str]] | Failed]) -> None:
        self.marked.clear()
        self.refresh_list()
        if result is None:  # Textual's type allows it; a WorkScreen always closes with a value
            return  # pragma: no cover
        if isinstance(result, Failed):
            self.notify(f"The batch stopped: {result.error!r}", severity="error", timeout=12)
            return
        message, lines = result
        self.push_screen(ReportScreen(message, lines))

    def action_rename(self) -> None:
        """n: rename the marked books (or the highlighted one) from their metadata."""
        paths = self._targets()
        if paths:
            self.push_screen(RenameScreen(paths, self.defaults), lambda r: self._do_rename(paths, r))

    def _do_rename(self, paths: list[Path], result: Optional[tuple[str, bool]]) -> None:
        if result is None:
            return
        pattern, auto = result
        self.defaults.rename_pattern, self.defaults.rename_after_clean = pattern, auto
        problem = save_defaults(self.defaults)
        if problem:
            self.notify(problem, severity="warning", timeout=12)
        done, failed = 0, []
        for p in paths:
            try:
                new = rename_book(p, pattern)
            except (OSError, RenameError) as e:
                failed.append(f"{shown_name(p)}: {e}")
                continue
            if new is not None:
                done += 1
                if p in self.marked:
                    self.marked = (self.marked - {p}) | {new}
        self.notify(f"Renamed {plural(done, 'book')}." + (f" Failed: {'; '.join(failed)}" if failed else ""), timeout=8)
        self.refresh_list()

    def action_rules(self) -> None:
        """u: edit your find-and-replace rules (and try them on the highlighted book)."""
        self.push_screen(RulesScreen(self._selected()))

    def action_fonts(self) -> None:
        """f: install fonts on the Kobo (and remove old ones)."""
        if self.busy:  # a Kobo copy ejects the device when it finishes
            self.notify("Still working on the last job. Please wait.", severity="warning")
            return
        self.push_screen(FontsScreen(self.defaults))

    def action_settings(self) -> None:
        """s: edit your defaults."""
        self.push_screen(SettingsScreen(self.defaults), self._settings_saved)

    def _settings_saved(self, d: Optional[Defaults]) -> None:
        if d is not None:
            self.defaults = d
            problem = save_defaults(d)
            self.notify(problem or "Settings saved.", severity="warning" if problem else "information")

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        """Enter or click on a row: scan the book, review it, write it."""
        if self.busy:
            self.notify("Still working on the last job. Please wait.", severity="warning")
            return
        if not event.row_key.value:
            return
        path = Path(event.row_key.value)
        job = WorkScreen(
            f"Opening {shown_name(path)}",
            lambda progress: scan_book(path, self.options, progress, self.defaults),
            can_stop=True,
        )
        self.push_screen(job, lambda result: self._scanned(path, result))

    def _scanned(self, path: Path, result: Optional[Scanned | Failed]) -> None:
        if result is None:  # Textual's type allows it; a WorkScreen always closes with a value
            return  # pragma: no cover
        if isinstance(result, Failed) and isinstance(result.error, Cancelled):
            self.notify(f"Stopped opening {shown_name(path)}.")
            return
        if isinstance(result, Failed):
            self.notify(f"Could not open {shown_name(path)}: {result.error}", severity="error", timeout=10)
            return
        s: Scanned = result
        for note in s.notes:
            self.notify(note.text, severity=note.level, timeout=8)
        if not s.issues and not s.markup and not s.replayed:
            self.notify(f"{shown_name(path)}: nothing to fix.")
            return
        self.push_screen(ReviewScreen(s), lambda r: self._reviewed(path, s, r))

    def _reviewed(self, path: Path, s: Scanned, r: ReviewResult) -> None:
        for note in save_review(s, r, self.options):
            self.notify(note.text, severity=note.level)
        choice = r.choice
        if choice is None:
            self.notify(f"{shown_name(path)}: no changes made.")
            return
        job = WorkScreen(
            f"Saving {shown_name(path)}", lambda progress: write_in_library(path, s, choice, self.defaults)
        )
        self.push_screen(job, lambda result: self._saved(f"Error cleaning {shown_name(path)}", result))

    def _saved(self, failed: str, result: Report | Failed) -> None:
        """A save job finished: say what happened and show the folder as it is now."""
        if isinstance(result, Failed):
            self.notify(f"{failed}: {result.error!r}", severity="error", timeout=12)
        else:
            self.notify(result.text, severity=result.level, timeout=12)
        self.refresh_list()

    # Search and sort

    def action_search(self) -> None:
        """/: show the search box."""
        box = self.query_one(SearchBox)
        box.add_class("shown")
        box.focus()

    def action_clear_search(self) -> None:
        """Esc in the search box: clear and hide it."""
        box = self.query_one(SearchBox)
        box.value = ""
        box.remove_class("shown")
        self.query_one(BookTable).focus()

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == "search":
            self.show_books_soon()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id == "search":
            self.query_one(BookTable).focus()

    def action_sort(self) -> None:
        """o: next sort order (remembered)."""
        self.sort = SORTS[(SORTS.index(self.sort) + 1) % len(SORTS)]
        problem = set_setting("library_sort", self.sort)
        self.show_books()
        self.notify(f"Sorted by {self.sort}." + (f" Not remembered: {problem}" if problem else ""))

    # Metadata

    def action_update(self) -> None:
        """d: clean a newer download of the highlighted book the same way; it takes the book's place."""
        path = self._target()
        if path is None:
            return
        downloads = Path.home() / "Downloads"
        prompt = f"Newer download of {shown_name(path)} (an .epub file):"
        start = Path(home_short(downloads)) if downloads.is_dir() else None
        self.push_screen(PathScreen(start, prompt, want_file=True), lambda new: self._update_from(path, new))

    def _update_from(self, path: Path, new: Optional[Path]) -> None:
        if new is None:
            return
        if self.busy:
            self.notify("Still working on the last job. Please wait.", severity="warning")
            return
        options = replace(self.options, update=str(path))

        def scan(progress: Progress) -> Scanned:
            s = scan_book(new, options, progress, self.defaults)
            s.stamp = file_stamp(path)  # saving replaces the library book: it must not change meanwhile
            return s

        job = WorkScreen(f"Opening {shown_name(new)}", scan, can_stop=True)
        self.push_screen(job, lambda result: self._scanned(path, result))

    def action_edit_metadata(self) -> None:
        """m: edit the highlighted book's title, authors, series, cover..."""
        path = self._target()
        if path is None:
            return
        stamp = file_stamp(path)
        try:
            book = EpubBook(path)
            meta = read_metadata(book)
        except (EpubError, OSError) as e:
            self.notify(f"Could not open {shown_name(path)}: {e}", severity="error")
            return
        self.push_screen(
            MetadataScreen(meta, with_format(path)), lambda new: self._save_metadata(path, book, new, stamp)
        )

    def _save_metadata(self, path: Path, book: EpubBook, meta: Optional[BookMeta], stamp: tuple[int, int]) -> None:
        """Write the edited book in place (in the background: big books take a moment)."""
        if meta is None:
            return
        job = WorkScreen(
            f"Saving {shown_name(path)}", lambda progress: save_metadata_in_library(path, book, meta, stamp)
        )
        self.push_screen(job, lambda result: self._saved(f"Not saved: {shown_name(path)}", result))

    # Split into volumes

    def action_split(self) -> None:
        """v: split the highlighted book into volumes by chapter ranges."""
        path = self._target()
        if path is None:
            return
        stamp = file_stamp(path)
        try:
            book = EpubBook(path)
            contents = read_contents(book)
            title = read_metadata(book).title or path.stem
        except (EpubError, OSError) as e:
            self.notify(f"Could not open {shown_name(path)}: {e}", severity="error")
            return
        if len(contents.chapters) < 2:
            self.notify(f"{shown_name(path)} has fewer than 2 chapters; nothing to split.", severity="warning")
            return
        self.push_screen(
            SplitScreen(shown_name(path), title, contents),
            lambda plan: self._start_split(path, book, contents, plan, stamp),
        )

    def _start_split(
        self, path: Path, book: EpubBook, contents: Contents, plan: Optional[SplitPlan], stamp: tuple[int, int]
    ) -> None:
        if plan is None:
            return
        self.busy = True
        self.notify(f"Writing {len(plan.volumes)} volumes from {shown_name(path)}...")
        self.run_worker(lambda: self._split_job(path, book, contents, plan, stamp), thread=True, group="jobs")

    def _split_job(
        self, path: Path, book: EpubBook, contents: Contents, plan: SplitPlan, stamp: tuple[int, int]
    ) -> None:
        """Runs in a background thread so the screen stays responsive."""
        try:
            report = split_in_library(path, book, contents, plan.volumes, plan.pattern, stamp)
        except Exception as e:  # a bug must not leave the library stuck on "still working"
            report = Report(f"Split failed, nothing was changed: {e!r}", "error")
        self.call_from_thread(self._job_done, report)

    # Bring in downloads

    def action_bring_in(self) -> None:
        """i: bring the books in your downloads folder into the library, cleaned."""
        if self.folder is None:
            return
        if self.busy:
            self.notify("Still working on the last job. Please wait.", severity="warning")
            return
        folder = downloads_folder(self.defaults)
        if not folder.is_dir():
            self.notify(f"No downloads folder at {home_short(folder)}: set one in Settings (s).", severity="error")
            return
        try:
            rows = find_downloads(folder, self.folder, self.books)
        except (ValueError, OSError) as e:
            self.notify(f"Could not read {home_short(folder)}: {e}", severity="error")
            return
        if not rows:
            self.notify(f"No EPUBs in {home_short(folder)}.")
            return
        self.push_screen(DownloadsScreen(rows, self.defaults), self._start_bring_in)

    def _start_bring_in(self, req: Optional[BringRequest]) -> None:
        if req is None or self.folder is None:
            return
        library = self.folder
        job = WorkScreen(
            f"Bringing in {plural(len(req.downloads), 'download')}",
            lambda progress: bring_in(req, library, self.options, progress, self.defaults),
            can_stop=True,
        )
        self.push_screen(job, self._batch_done)

    # Join

    def action_join(self) -> None:
        """j: join the marked books (parts of one story) into one book."""
        paths = self._targets()
        if not paths:
            return
        if len(paths) < 2 or not self.marked:
            self.notify("Mark the parts of one story with space, then press j to join them.", severity="warning")
            return
        stamps = {p: file_stamp(p) for p in paths}
        try:
            plan = plan_join(paths)
        except (JoinError, EpubError, OSError) as e:
            self.notify(f"Could not join: {e}", severity="error")
            return
        self.push_screen(JoinScreen(plan), lambda title: self._start_join(plan, title, stamps))

    def _start_join(self, plan: JoinPlan, title: Optional[str], stamps: dict[Path, tuple[int, int]]) -> None:
        if title is None:
            return
        self.busy = True
        self.notify(f"Joining {plural(len(plan.parts), 'book')}...")
        ordered = [stamps[p.path] for p in plan.parts]
        self.run_worker(lambda: self._join_job(plan, title, ordered), thread=True, group="jobs")

    def _join_job(self, plan: JoinPlan, title: str, stamps: list[tuple[int, int]]) -> None:
        """Runs in a background thread so the screen stays responsive."""
        try:
            report = join_in_library(plan, title, stamps)
        except Exception as e:  # a bug must not leave the library stuck on "still working"
            report = Report(f"Join failed, nothing was changed: {e!r}", "error")
        self.call_from_thread(self._job_done, report)  # its refresh forgets the parts moved to old/

    # Send to your reader

    def action_send(self) -> None:
        """k: copy the marked books (or the highlighted one) to a connected e-reader (or the send folder)."""
        paths = self._targets()
        if not paths:
            return
        target = find_send_target(self.defaults)
        if target is None:
            self.notify(
                "No e-reader found. Plug it in and tap Connect on it, then press k again "
                "(or set a send folder in Settings, s).",
                severity="warning",
                timeout=8,
            )
            return
        self.push_screen(SendScreen(paths, target, self.defaults), lambda c: self._start_send(paths, target, c))

    def _start_send(self, paths: list[Path], kobo: Reader, choice: Optional[SendChoice]) -> None:
        if choice is None:
            return
        self.busy = True
        self.notify(f"Copying {plural(len(paths), 'book')} to {kobo.name}...")
        self.run_worker(lambda: self._send_job(paths, kobo, choice), thread=True, group="jobs")

    def _send_job(self, paths: list[Path], kobo: Reader, choice: SendChoice) -> None:
        """Runs in a background thread (converting a big book to KEPUB takes a while)."""
        try:
            report = send_books(paths, kobo, choice.as_kepub, choice.eject, self.defaults)
        except Exception as e:  # a bug must not leave the library stuck on "still working"
            report = Report(f"Copying to {kobo.name} stopped: {e!r}", "error")
        self.call_from_thread(self._job_done, report)

    def _job_done(self, report: Report) -> None:
        self.busy = False
        self.notify(report.text, severity=report.level, timeout=10)
        self.refresh_list()

    # Folder and quit

    def action_change_folder(self) -> None:
        """c: choose another folder (remembered for next time)."""
        self.push_screen(PathScreen(self.folder), self._folder_chosen)

    def action_refresh(self) -> None:
        """r: reload the list."""
        if self.folder is not None:
            self.refresh_list()

    async def action_quit_app(self) -> None:
        """q: quit (waits for a running job)."""
        await self.action_quit()
