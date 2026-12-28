"""The 'bring in downloads' dialog: what each download would become, ticked to bring in."""

from __future__ import annotations

from typing import Optional

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Label

from sift.common.filenames import shown_name
from sift.common.textutil import plural
from sift.files.settings import Defaults
from sift.session import SKIP, BringRequest, Download
from sift.tui.screens import DIALOG_CSS, format_buttons
from sift.tui.widgets import Button, Checkbox


class DownloadsScreen(ModalScreen[Optional[BringRequest]]):
    """Pick which downloads to bring into the library. Closes with the request, or None."""

    DEFAULT_CSS = (
        "DownloadsScreen { align: center middle; }"
        + DIALOG_CSS
        + """
    .note { color: $text-muted; width: 100%; }
    .row-note { padding-left: 4; }
    #download-rows { height: auto; max-height: 46vh; }  /* leaves the buttons on a 24-row terminal */
    """
    )
    BINDINGS = [Binding("escape", "cancel", "Cancel")]

    def __init__(self, rows: list[Download], defaults: Defaults) -> None:
        super().__init__()
        self.rows, self.defaults = rows, defaults

    def compose(self) -> ComposeResult:
        d = self.defaults
        with Vertical(id="dialog", classes="modal-body") as box:
            box.border_title = "Bring in downloads"
            yield Label(f"{plural(len(self.rows), 'download')} found. Bring the ticked ones into the library?")
            with VerticalScroll(id="download-rows"):
                for k, row in enumerate(self.rows):
                    name = Text(shown_name(row.path), style="bold")
                    if row.kind == SKIP:
                        yield Label(Text("  ").append_text(name), classes="note")
                    else:
                        yield Checkbox(name, value=row.ticked, id=f"row-{k}", classes="download")
                    yield Label(Text(row.note), classes="note row-note")  # its own lines: it can be long
            yield Label(
                "Newer downloads repeat your last clean and replace their book; new books get "
                "the default fixes. Updates keep their book's format. Downloads move to old/.",
                classes="note",
            )
            yield Checkbox("Also repair page structure", value=d.repair_markup, id="repair")
            if d.rename_pattern:
                yield Checkbox(Text(f"Rename: {d.rename_pattern}"), value=d.rename_after_clean, id="rename")
            with Horizontal():
                yield from format_buttons(d, "Bring in as EPUB", "Bring in as KEPUB")
                yield Button("Cancel", id="cancel")

    def on_mount(self) -> None:
        self.query_one(f"#{'kepub' if self.defaults.format == 'kepub' else 'epub'}", Button).focus()

    def _ticked(self, box_id: str) -> bool:
        boxes = self.query(f"#{box_id}")
        return bool(boxes) and boxes.first(Checkbox).value

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        fmt = event.button.id
        if fmt is None or fmt == "cancel":
            self.dismiss(None)
            return
        chosen = [row for k, row in enumerate(self.rows) if row.kind != SKIP and self._ticked(f"row-{k}")]
        if not chosen:
            self.app.notify("Nothing is ticked.", severity="warning")
            return
        self.dismiss(BringRequest(chosen, fmt, self._ticked("repair"), self._ticked("rename")))

    def action_cancel(self) -> None:
        """Esc: close without bringing anything in."""
        self.dismiss(None)
