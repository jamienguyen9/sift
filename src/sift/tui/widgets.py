"""Shared widgets with Sift's look."""

from __future__ import annotations

from importlib.metadata import PackageNotFoundError, version

from rich.text import Text
from textual.app import ComposeResult
from textual.containers import Horizontal
from textual.widgets import Button as TextualButton
from textual.widgets import Checkbox as TextualCheckbox
from textual.widgets import Label

try:
    VERSION = version("sift")
except PackageNotFoundError:  # running from a checkout that isn't installed
    from sift import __version__ as VERSION


class AppHeader(Horizontal):
    """Sift's header: name and version on the left, what you're working on on the right."""

    def __init__(self, context: str = "") -> None:
        super().__init__()
        self.context = context

    def compose(self) -> ComposeResult:
        yield Label(Text.assemble(("Sift", "bold"), " ", (VERSION, "dim")), id="app-title")
        yield Label(Text(self.context), id="app-context")  # file names may hold "[...]"

    def set_context(self, text: str) -> None:
        """Change the right-hand text (a folder or a book)."""
        self.context = text
        self.query_one("#app-context", Label).update(Text(text))


class Button(TextualButton):
    """A slim one-line button: solid colour, no 3D border, underlined when focused."""

    DEFAULT_CSS = """
    Button.-textual-compact.-style-default {
        min-width: 10;
        padding: 0 2;
        &.-plain { background: $panel-lighten-1; color: $text; }
        &:hover { tint: $foreground 10%; }
        &:focus { text-style: bold underline; tint: $foreground 15%; }
        &.-active { tint: $background 30%; }
    }
    """

    def __init__(self, *args, compact: bool = True, **kwargs) -> None:
        super().__init__(*args, compact=compact, **kwargs)
        self.set_class(self.variant == "default", "-plain")  # Textual gives plain buttons no class

    def watch_variant(self, old_variant: str, variant: str) -> None:
        super().watch_variant(old_variant, variant)
        self.set_class(variant == "default", "-plain")


class Checkbox(TextualCheckbox):
    """A checkbox that draws its X only when ticked: Textual's always draws one and only changes
    its colour, so screen readers and monochrome screens read every box as ticked."""

    @property
    def BUTTON_INNER(self) -> str:  # type: ignore[override]  # Textual reads it on every render
        return "X" if self.value else " "
