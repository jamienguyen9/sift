"""The 'send to your reader' dialog (one book, or every marked book): a Kobo, a PocketBook or your send folder."""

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
from sift.device.reader import KOBO, Reader, has_copy
from sift.files.settings import Defaults
from sift.tui.screens import DIALOG_CSS
from sift.tui.widgets import Button, Checkbox


@dataclass
class SendChoice:
    """How to send: convert to KEPUB first (Kobo only)? eject afterwards?"""

    as_kepub: bool
    eject: bool


class SendScreen(ModalScreen[Optional[SendChoice]]):
    """Confirm sending books to a reader or the send folder."""

    DEFAULT_CSS = "SendScreen { align: center middle; }" + DIALOG_CSS + ".note { color: $text-muted; }"
    BINDINGS = [Binding("escape", "cancel", "Cancel")]

    def __init__(self, books: list[Path], target: Reader, defaults: Optional[Defaults] = None) -> None:
        super().__init__()
        self.books, self.target = books, target
        self.defaults = defaults or Defaults()

    def compose(self) -> ComposeResult:
        kobo = self.target.kind == KOBO
        offer_kepub = kobo and not all(fmt_of(b) == "kepub" for b in self.books)
        what = shown_name(self.books[0]) if len(self.books) == 1 else f"{len(self.books)} books"
        with Vertical(id="dialog", classes="modal-body") as box:
            box.border_title = Text(f"Send to {self.target.name}" if self.target.removable else "Send")
            yield Label(Text(f"Send {what} to {self.target.name} ({self.target.root})?"))
            if offer_kepub:
                yield Label("KEPUB is Kobo's faster format, with better page turns and stats.", classes="note")
            if any(has_copy(self.target, b) for b in self.books):
                yield Label(
                    "Copies already there are replaced. Your reading position is kept if the file name and "
                    "format stay the same; a copy under another name stays too if you started it (or Sift can't tell).",
                    classes="note",
                )
            if self.target.removable:
                yield Checkbox(Text(f"Eject {self.target.name} when done"), value=self.defaults.eject, id="eject")
            with Horizontal():
                if offer_kepub:
                    yield Button("Send as KEPUB", id="kepub", variant="primary")
                    yield Button("Send as EPUB", id="epub")
                else:
                    yield Button("Send", id="send", variant="primary")
                yield Button("Cancel", id="cancel")

    def on_mount(self) -> None:
        preferred = "kepub" if self.defaults.kobo_as_kepub else "epub"
        buttons = self.query(f"#{preferred}")
        (buttons.first() if buttons else self.query("Button").first()).focus()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        if event.button.id == "cancel":
            self.dismiss(None)
            return
        boxes = self.query("#eject")
        self.dismiss(SendChoice(event.button.id == "kepub", bool(boxes) and boxes.first(Checkbox).value))

    def action_cancel(self) -> None:
        """Esc: close without sending."""
        self.dismiss(None)
