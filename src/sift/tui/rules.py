"""The rules editor: edit rules.toml, see problems as you type, try rules on text or a book."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Footer, Input, Static, TextArea

from sift.clean.rules import EXAMPLE, Rule, book_paragraphs, parse_rules, report, rules_file, try_rules
from sift.common.errors import EpubError
from sift.common.filenames import scratch, shown_name
from sift.common.textutil import plural
from sift.epub.book import EpubBook
from sift.epub.metadata import read_metadata
from sift.tui.paths import home_short
from sift.tui.theme import style


class RulesScreen(ModalScreen[None]):
    """Edit your find-and-replace rules. Ctrl+S saves; nothing is written before that."""

    DEFAULT_CSS = """
    RulesScreen { align: center middle; }
    #rules { width: 98%; height: 1fr; margin: 1 0 0 0; padding: 0 1; border-subtitle-color: $text-muted; }
    #rules-body { height: 1fr; }
    #editor { width: 1fr; }
    #side { width: 46; }
    #status-box { height: 1fr; }
    #try { height: 8; }
    #result-box { height: 1fr; }
    #book-box { height: 1fr; }
    """
    BINDINGS = [
        Binding("ctrl+s", "save", "Save"),
        Binding("ctrl+t", "count", "Count in book"),
        Binding("escape", "close", "Close"),
    ]

    def __init__(self, book: Optional[Path] = None) -> None:
        super().__init__()
        self.book = book  # the book highlighted in the library, for "count in book"
        self.path = rules_file()
        try:  # bad UTF-8 is still shown: saving must never swap your rules for the example
            self.saved_text = self.path.read_text("utf-8", errors="replace") if self.path.is_file() else ""
        except OSError:
            self.saved_text = ""
        self.rules: list[Rule] = []
        self.discard_armed = False  # Esc twice discards unsaved changes

    def compose(self) -> ComposeResult:
        exists = self.path.is_file()
        with Vertical(id="rules", classes="modal-body") as box:
            box.border_title = "Your rules"
            box.border_subtitle = Text(home_short(self.path) + ("" if exists else "  (new: Ctrl+S saves)"))
            with Horizontal(id="rules-body"):
                editor = TextArea(
                    self.saved_text or EXAMPLE,
                    id="editor",
                    classes="section",
                    show_line_numbers=True,
                    tab_behavior="indent",
                    soft_wrap=False,  # TOML is easier to read unwrapped
                )
                editor.border_title = Text(self.path.name)
                yield editor
                with Vertical(id="side"):
                    with VerticalScroll(id="status-box", classes="section") as rules:
                        rules.border_title = "Rules"
                        yield Static("", id="status")
                    with Vertical(id="try", classes="section") as trial:
                        trial.border_title = "Try them on some text"
                        yield Input(placeholder="He nodded [TL Note: a pun] and left.", id="sample")
                        with VerticalScroll(id="result-box"):
                            yield Static("", id="result")
                    with VerticalScroll(id="book-box", classes="section") as counts:
                        counts.border_title = "In this book"
                        counts.border_subtitle = Text(
                            f"Ctrl+T counts matches in {shown_name(self.book)}"
                            if self.book
                            else "Highlight a book first"
                        )
                        yield Static("", id="book-result")
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#editor", TextArea).focus()
        self.check()

    # Checking as you type

    def check(self) -> None:
        """Parse the editor text and list the rules (or what's wrong with them)."""
        self.rules, problems = parse_rules(self.query_one("#editor", TextArea).text, self.path.name)
        out = Text()
        for r in self.rules:
            out.append("ok  ", style=style("sift-added", "bold"))
            out.append(r.name)
            what = (
                "removes matching paragraphs" if r.remove_paragraph else f"→ “{r.replace}”" if r.replace else "deletes"
            )
            extras = [x for x, on in (("not ticked", not r.selected), ("titles too", r.titles)) if on]
            if r.books:
                extras.append("only " + ", ".join(r.books))
            out.append(f"  {what}" + (f" ({'; '.join(extras)})" if extras else "") + "\n", style="dim")
            if r.warning:
                out.append(f"    warning: {r.warning}\n", style=style("sift-flagged"))
        for p in problems:
            out.append("!!  ", style=style("sift-removed", "bold"))
            out.append(p.removeprefix(f"{self.path.name} ") + "\n", style=style("sift-removed"))
        if not self.rules and not problems:
            out.append("No rules yet. Add a [[rule]] on the left.", style="dim")
        self.query_one("#status", Static).update(out)
        self.show_sample()

    def show_sample(self) -> None:
        """Apply the rules to the sample text and show what changes."""
        sample = self.query_one("#sample", Input).value
        out = Text()
        if sample:
            result, changes = try_rules(self.rules, sample)
            if not changes:
                out.append("No rule matches this text.", style="dim")
            elif result == "" and any(rep is None for _, _, rep, _ in changes):
                out.append("Paragraph removed", style=style("sift-removed", "bold"))
                out.append(f" by “{changes[0][3]}”", style="dim")
            else:
                pos = 0
                for start, end, rep, _ in changes:
                    out.append(sample[pos:start])
                    out.append(sample[start:end], style=style("sift-removed", "strike"))
                    out.append(rep or "", style=style("sift-added", "bold"))
                    pos = end
                out.append(sample[pos:] + "\n")
                out.append(result, style="bold")
        self.query_one("#result", Static).update(out)

    def on_text_area_changed(self, event: TextArea.Changed) -> None:
        self.discard_armed = False
        self.check()

    def on_input_changed(self, event: Input.Changed) -> None:
        self.show_sample()

    # Counting in a book

    def action_count(self) -> None:
        """Ctrl+T: how often each rule matches in the highlighted book."""
        if self.book is None:
            self.notify("Highlight a book in the library first.", severity="warning")
            return
        self.query_one("#book-result", Static).update(
            Text(f"Reading {shown_name(self.book)}... (big books take a few seconds)")
        )
        self._count(list(self.rules), self.book)

    @work(thread=True, exclusive=True, group="rules")
    def _count(self, rules: list[Rule], path: Path) -> None:
        """Runs in the background: loading a big book takes a while."""
        try:
            book = EpubBook(path)
            book.load(book.language.split("-")[0] or "en")
        except (EpubError, OSError) as e:
            self.app.call_from_thread(
                self.query_one("#book-result", Static).update, Text(f"Could not read the book: {e}")
            )
            return
        reports = report(rules, read_metadata(book).title, path.name, book_paragraphs(book))
        out = Text()
        for r in reports:
            out.append(r.rule.name, style="bold")
            if not r.applies:
                out.append("  not for this book\n", style="dim")
                continue
            out.append(f"  {plural(r.count, 'match', 'matches')}\n", style=style("sift-count"))
            for ex in r.examples:
                out.append(f"  {ex}\n", style="dim")
        self.app.call_from_thread(self.query_one("#book-result", Static).update, out)

    # Saving and closing

    def action_save(self) -> None:
        """Ctrl+S: write rules.toml (rules with problems are kept in the file but skipped)."""
        text = self.query_one("#editor", TextArea).text
        problems = parse_rules(text, self.path.name)[1]
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = scratch(self.path.parent)  # its own name: another window may be saving too
            try:
                tmp.write_text(text, "utf-8")
                tmp.replace(self.path)
            finally:
                tmp.unlink(missing_ok=True)
        except OSError as e:
            self.notify(f"Not saved: {e}", severity="error")
            return
        self.saved_text = text
        if problems:
            self.notify(
                f"Saved, but {plural(len(problems), 'rule')} with problems are skipped until fixed."
                if len(problems) > 1
                else "Saved, but 1 rule with a problem is skipped until fixed.",
                severity="warning",
            )
        else:
            self.notify(f"Saved {plural(len(self.rules), 'rule')}. They apply to the next scan.")

    def action_close(self) -> None:
        """Esc: close (twice to throw away unsaved changes)."""
        changed = self.query_one("#editor", TextArea).text != (self.saved_text or EXAMPLE)
        if changed and not self.discard_armed:
            self.discard_armed = True
            self.notify("You have unsaved changes: Ctrl+S saves, Esc again throws them away.", severity="warning")
            return
        self.dismiss(None)
