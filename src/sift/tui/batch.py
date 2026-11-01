"""The 'clean marked books' dialog, and the report shown when a batch is done."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Checkbox, Label, Static

from sift.files.library import with_format
from sift.files.settings import Defaults
from sift.session import BatchRequest
from sift.tui.screens import DIALOG_CSS
from sift.tui.widgets import Button


class BatchScreen(ModalScreen[Optional[BatchRequest]]):
    """Confirm an unattended clean of the marked books."""

    DEFAULT_CSS = "BatchScreen { align: center middle; }" + DIALOG_CSS + ".note { color: $text-muted; }"
    BINDINGS = [Binding("escape", "cancel", "Cancel")]
    SHOW = 8  # book names listed before "and N more"

    def __init__(self, paths: list[Path], defaults: Defaults, kobo_name: str = "") -> None:
        super().__init__()
        self.paths, self.defaults, self.kobo_name = paths, defaults, kobo_name

    def compose(self) -> ComposeResult:
        d = self.defaults
        names = [with_format(p) for p in self.paths[: self.SHOW]]
        if len(self.paths) > self.SHOW:
            names.append(f"... and {len(self.paths) - self.SHOW} more")
        with Vertical(id="dialog", classes="modal-body") as box:
            box.border_title = "Clean marked books"
            yield Label(f"Clean {len(self.paths)} book(s) with the default fixes, without reviewing them?")
            yield Label(Text("\n".join(f"  {n}" for n in names)), classes="note")
            yield Label(
                "Uses the fixes that are on by default in the review screen\n"
                "(or your picks, for books you reviewed before).\n"
                "Originals move to old/ with a log of every change.",
                classes="note",
            )
            yield Checkbox("Also repair page structure", value=d.repair_markup, id="repair")
            if d.rename_pattern:
                yield Checkbox(Text(f"Rename: {d.rename_pattern}"), value=d.rename_after_clean, id="rename")
            if self.kobo_name:
                label = f"Copy to {self.kobo_name}{' and eject it' if d.eject else ''}"
                yield Checkbox(Text(label), value=d.send_to_kobo, id="send-kobo")
            with Horizontal():
                yield Button("Clean as EPUB", id="epub", variant="primary")
                yield Button("Clean as KEPUB", id="kepub", variant="warning")
                yield Button("Cancel", id="cancel")

    def on_mount(self) -> None:
        self.query_one(f"#{'kepub' if self.defaults.format == 'kepub' else 'epub'}", Button).focus()

    def _ticked(self, box_id: str) -> bool:
        boxes = self.query(f"#{box_id}")
        return bool(boxes) and boxes.first(Checkbox).value

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        if event.button.id == "cancel":
            self.dismiss(None)
            return
        self.dismiss(
            BatchRequest(
                self.paths, event.button.id, self._ticked("repair"), self._ticked("send-kobo"), self._ticked("rename")
            )
        )

    def action_cancel(self) -> None:
        """Esc: close without cleaning."""
        self.dismiss(None)


class ReportScreen(ModalScreen[None]):
    """Show what a batch did, one line per book."""

    DEFAULT_CSS = """
    ReportScreen { align: center middle; }
    #report { width: 100; height: 80%; padding: 0 1; }
    #report-lines { height: 1fr; }
    """
    BINDINGS = [Binding("escape", "close", "Close"), Binding("enter", "close", "Close")]

    def __init__(self, title: str, lines: list[str]) -> None:
        super().__init__()
        self.report_title, self.lines = title, lines

    def compose(self) -> ComposeResult:
        with Vertical(id="report", classes="modal-body") as box:
            box.border_title = self.report_title
            with VerticalScroll(id="report-lines"):
                yield Static("\n".join(self.lines), markup=False, id="report-text")
            yield Button("OK", id="ok", variant="primary")

    def on_mount(self) -> None:
        self.query_one("#ok", Button).focus()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.dismiss(None)

    def action_close(self) -> None:
        self.dismiss(None)
