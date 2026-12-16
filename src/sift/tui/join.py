"""The 'join books' dialog: the parts in reading order, what is left out, and the joined title."""

from __future__ import annotations

from typing import Optional

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import DataTable, Input, Label, Static

from sift.common.filenames import with_format
from sift.epub.join import JoinPlan
from sift.session import join_details
from sift.tui.theme import style
from sift.tui.widgets import Button


class JoinScreen(ModalScreen[Optional[str]]):
    """Check the parts and their order, then name the joined book. Closes with the title, or None."""

    DEFAULT_CSS = """
    JoinScreen { align: center middle; }
    #join-dialog { width: 90%; height: 80%; padding: 0 1; }
    #parts { height: 1fr; }
    #join-notes { height: auto; max-height: 10; }
    #join-buttons { height: auto; margin-top: 1; align-horizontal: right; }
    #join-buttons Button { margin-left: 1; }
    """
    BINDINGS = [Binding("ctrl+s", "join", "Join"), Binding("escape", "cancel", "Cancel")]

    def __init__(self, plan: JoinPlan) -> None:
        super().__init__()
        self.plan = plan

    def compose(self) -> ComposeResult:
        with Vertical(id="join-dialog", classes="modal-body") as box:
            box.border_title = "Join into one book"
            yield Label("The parts, in reading order. Repeated chapters are left out; covers stay.", classes="note")
            yield DataTable(id="parts", cursor_type="row", zebra_stripes=True)
            with VerticalScroll(id="join-notes"):
                yield Static("", id="join-details")
            yield Label("Title of the joined book:")
            yield Input(value=self.plan.title, id="join-title")
            with Horizontal(id="join-buttons"):
                yield Button("Join", id="join", variant="success")
                yield Button("Cancel", id="cancel")

    def on_mount(self) -> None:
        table = self.query_one(DataTable)
        table.add_columns("Part", "Chapters", "Count")
        for part in self.plan.parts:
            span = f"{part.keep[0].number}-{part.keep[-1].number}" if part.keep else "-"
            table.add_row(Text(with_format(part.path)), span, str(len(part.keep)))
        details = join_details(self.plan)
        text = Text("\n".join(details[: len(details) - len(self.plan.warnings)]))
        for w in self.plan.warnings:
            text.append(f"\n{w}", style=style("sift-flagged"))
        self.query_one("#join-details", Static).update(text)
        self.query_one("#join-title", Input).focus()

    def action_join(self) -> None:
        """Ctrl+S / Join: close with the title (the proposed one if left empty)."""
        self.dismiss(self.query_one("#join-title", Input).value.strip() or self.plan.title)

    def action_cancel(self) -> None:
        """Esc / Cancel: close without joining."""
        self.dismiss(None)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        self.action_join()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        if event.button.id == "join":
            self.action_join()
        else:
            self.action_cancel()
