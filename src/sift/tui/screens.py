"""Pop-up dialogs (output format, 'edit this fix', yes/no) and the base for dialogs you type in."""

from __future__ import annotations

from typing import Optional, TypeVar

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Input, Label, Select, TextArea

from sift.common.textutil import plural
from sift.device.reader import KOBO, Reader
from sift.files.settings import Defaults
from sift.tui.widgets import Button, Checkbox

DIALOG_CSS = """
#dialog { width: 72; height: auto; }
#dialog Label { width: 100%; }  /* wrap, never cut off */
#dialog Horizontal { height: auto; align-horizontal: center; margin-top: 1; }
#dialog Button { margin: 0 1; }
"""


def format_buttons(d: Defaults, epub: str, kepub: str) -> tuple[Button, Button]:
    """The EPUB and KEPUB buttons. Only your usual format gets the accent colour, so it stands out."""
    usual = "kepub" if d.format == "kepub" else "epub"
    return (
        Button(epub, id="epub", variant="primary" if usual == "epub" else "default"),
        Button(kepub, id="kepub", variant="primary" if usual == "kepub" else "default"),
    )


def send_label(target: Reader, d: Defaults) -> Text:
    """'Copy to KOBOeReader as KEPUB and eject it': the copy's format follows your settings,
    not the button picked for the saved file (session.kobo_wants_kepub). Folders are never ejected."""
    kepub = " as KEPUB" if target.kind == KOBO and d.kobo_as_kepub else ""
    return Text(f"Copy to {target.name}{kepub}{' and eject it' if d.eject and target.removable else ''}")


class FormatScreen(ModalScreen[Optional[tuple[str, bool, bool]]]):
    """Final step: output format, the optional page-structure repair, and sending to your reader."""

    DEFAULT_CSS = (
        "FormatScreen { align: center middle; }"
        + DIALOG_CSS
        + """
    #dialog Checkbox { margin-top: 1; }
    #markup-detail { color: $text-muted; }
    #saves-to { margin-top: 1; }
    .hint { color: $text-muted; }
    """
    )
    BINDINGS = [Binding("escape", "cancel", "Cancel")]

    def __init__(
        self,
        n: int,
        markup: str = "",
        target: Optional[Reader] = None,
        defaults: Optional[Defaults] = None,
        saves_to: str = "",  # where the result goes, and what happens to the original
    ) -> None:
        super().__init__()
        self.n, self.markup, self.target, self.saves_to = n, markup, target, saves_to
        self.defaults = defaults or Defaults()

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog", classes="modal-body") as box:
            box.border_title = "Apply"
            yield Label(f"Apply {plural(self.n, 'selected fix', 'selected fixes')}. Save the book as:")
            yield Label("  EPUB: works on every reader.", classes="hint")
            yield Label("  KEPUB: Kobo's own format: faster, with reading stats.", classes="hint")
            if self.saves_to:
                yield Label(Text(self.saves_to), id="saves-to")
            if self.markup:
                yield Checkbox(
                    "Also repair page structure (invalid HTML upsets some readers)",
                    value=self.defaults.repair_markup,
                    id="repair",
                )
                yield Label(Text(self.markup), id="markup-detail")
            if self.target is not None:
                yield Checkbox(send_label(self.target, self.defaults), value=self.defaults.send_to_kobo, id="send-copy")
            with Horizontal():
                yield from format_buttons(self.defaults, "EPUB", "KEPUB (Kobo)")
                yield Button("Cancel", id="cancel")

    def on_mount(self) -> None:
        if self.defaults.format in ("epub", "kepub"):  # your usual format: Enter picks it
            self.query_one(f"#{self.defaults.format}", Button).focus()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        """Close with (format, repair markup, send a copy) or None."""
        event.stop()
        fmt = event.button.id
        if fmt is None or fmt == "cancel":
            self.dismiss(None)
            return
        repair = bool(self.markup) and self.query_one("#repair", Checkbox).value
        send = self.target is not None and self.query_one("#send-copy", Checkbox).value
        self.dismiss((fmt, repair, send))

    def action_cancel(self) -> None:
        """Esc: close without choosing."""
        self.dismiss(None)


class ConfirmScreen(ModalScreen[bool]):
    """Yes / No question."""

    DEFAULT_CSS = "ConfirmScreen { align: center middle; }" + DIALOG_CSS
    BINDINGS = [Binding("escape", "no", "No")]

    def __init__(self, question: str, yes: str = "Yes", no: str = "No") -> None:
        super().__init__()
        self.question, self.yes, self.no = question, yes, no

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog", classes="modal-body") as box:
            box.border_title = "Confirm"
            yield Label(Text(self.question))
            with Horizontal():
                yield Button(self.yes, id="yes", variant="error")
                yield Button(self.no, id="no", variant="primary")

    def on_mount(self) -> None:
        self.query_one("#no", Button).focus()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.dismiss(event.button.id == "yes")

    def action_no(self) -> None:
        self.dismiss(False)


Result = TypeVar("Result")


class EditDialog(ModalScreen[Result]):
    """A dialog with fields to fill in: Esc and Cancel ask first if any of them changed.

    Subclasses bind escape to 'cancel', ctrl+s to their save, and yield a Footer or a hint line."""

    QUESTION = "Throw away your changes?"
    _opened_with: Optional[list] = None

    def on_mount(self) -> None:
        self.call_after_refresh(self._remember)  # after the subclass has filled its fields

    def _values(self) -> list:
        fields = (w for w in self.query("*") if isinstance(w, (Input, TextArea, Select, Checkbox)))
        return [w.text if isinstance(w, TextArea) else w.value for w in fields]

    def _remember(self) -> None:
        self._opened_with = self._values()

    def changed(self) -> bool:
        return self._opened_with is not None and self._values() != self._opened_with

    def action_cancel(self) -> None:
        """Esc / Cancel."""
        if not self.changed():
            self.discard()
            return
        ask = ConfirmScreen(self.QUESTION, yes="Discard", no="Keep editing")
        self.app.push_screen(ask, lambda yes: self.discard() if yes else None)

    def discard(self) -> None:
        """Close without saving."""
        self.dismiss(None)


class EditScreen(EditDialog[Optional[str]]):
    """Ask the user for replacement text."""

    DEFAULT_CSS = "EditScreen { align: center middle; }" + DIALOG_CSS
    BINDINGS = [Binding("ctrl+s", "save", "Save"), Binding("escape", "cancel", "Cancel")]

    def __init__(self, prompt: str, value: str) -> None:
        super().__init__()
        self.prompt, self.value = prompt, value

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog", classes="modal-body") as box:
            box.border_title = "Edit fix"
            yield Label(Text(self.prompt))  # may quote the book's text
            yield Input(value=self.value, id="value")
            yield Label("Enter to save · Esc to cancel")

    def on_mount(self) -> None:
        self.query_one(Input).focus()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        """Enter: return the typed text."""
        event.stop()
        self.action_save()

    def action_save(self) -> None:
        self.dismiss(self.query_one(Input).value)
