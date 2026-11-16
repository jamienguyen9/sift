"""The 'send to Kobo' dialog (one book, or every marked book)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Label

from sift.common.filenames import fmt_of, shown_name
from sift.device.kobo import Kobo, has_copy
from sift.files.settings import Defaults
from sift.tui.screens import DIALOG_CSS
from sift.tui.widgets import Button, Checkbox


@dataclass
class SendChoice:
    """How to send: convert to KEPUB first? eject afterwards?"""

    as_kepub: bool
    eject: bool


class KoboScreen(ModalScreen[Optional[SendChoice]]):
    """Confirm sending books to the Kobo."""

    DEFAULT_CSS = "KoboScreen { align: center middle; }" + DIALOG_CSS + ".note { color: $text-muted; }"
    BINDINGS = [Binding("escape", "cancel", "Cancel")]

    def __init__(self, books: list[Path], kobo: Kobo, defaults: Optional[Defaults] = None) -> None:
        super().__init__()
        self.books, self.kobo = books, kobo
        self.defaults = defaults or Defaults()

    def compose(self) -> ComposeResult:
        all_kepub = all(fmt_of(b) == "kepub" for b in self.books)
        what = shown_name(self.books[0]) if len(self.books) == 1 else f"{len(self.books)} books"
        with Vertical(id="dialog", classes="modal-body") as box:
            box.border_title = "Send to Kobo"
            yield Label(Text(f"Send {what} to {self.kobo.name} ({self.kobo.root})?"))
            if not all_kepub:
                yield Label("KEPUB is Kobo's faster format, with better page turns and stats.", classes="note")
            if any(has_copy(self.kobo, b) for b in self.books):
                yield Label(
                    "Copies already on the Kobo are replaced. Your reading position is kept if the file name and "
                    "format stay the same; a copy you have started under another name or format stays too.",
                    classes="note",
                )
            yield Checkbox("Eject the Kobo when done", value=self.defaults.eject, id="eject")
            with Horizontal():
                if all_kepub:
                    yield Button("Send", id="kepub", variant="primary")
                else:
                    yield Button("Send as KEPUB", id="kepub", variant="primary")
                    yield Button("Send as EPUB", id="epub")
                yield Button("Cancel", id="cancel")

    def on_mount(self) -> None:
        preferred = "kepub" if self.defaults.kobo_as_kepub else "epub"
        buttons = self.query(f"#{preferred}")
        (buttons.first() if buttons else self.query_one("#kepub")).focus()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        if event.button.id == "cancel":
            self.dismiss(None)
            return
        self.dismiss(SendChoice(event.button.id == "kepub", self.query_one("#eject", Checkbox).value))

    def action_cancel(self) -> None:
        """Esc: close without sending."""
        self.dismiss(None)
