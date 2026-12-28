"""The 'rename from metadata' dialog, with a live preview of the new names."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import Footer, Input, Label, Static

from sift.common.filenames import book_stem, shown_name
from sift.common.textutil import plural
from sift.files.rename import EXAMPLE, FIELDS, RenameError, check_pattern, new_name
from sift.files.settings import Defaults
from sift.tui.screens import EditDialog
from sift.tui.theme import style
from sift.tui.widgets import Button, Checkbox


class RenameScreen(EditDialog[Optional[tuple[str, bool]]]):
    """Choose a name pattern. Closes with (pattern, rename after cleaning) or None."""

    DEFAULT_CSS = """
    RenameScreen { align: center middle; }
    #rename { width: 100; height: 80%; padding: 0 1; }
    #rename-preview { height: 1fr; border: round $panel; }
    .note { color: $text-muted; }
    #rename-buttons { height: auto; margin-top: 1; align-horizontal: right; }
    #rename-buttons Button { margin-left: 1; }
    """
    BINDINGS = [Binding("ctrl+s", "rename", "Rename"), Binding("escape", "cancel", "Cancel")]
    SHOW = 30  # books shown in the preview

    def __init__(self, paths: list[Path], defaults: Defaults) -> None:
        super().__init__()
        self.paths, self.defaults = paths, defaults
        self.ok = False

    def compose(self) -> ComposeResult:
        with Vertical(id="rename", classes="modal-body") as box:
            box.border_title = "Rename from metadata"
            yield Label(f"{plural(len(self.paths), 'book')}. Pattern:")
            yield Input(value=self.defaults.rename_pattern or EXAMPLE, id="pattern")
            yield Static(
                Text(
                    "Fields: " + " ".join(f"{{{f}}}" for f in FIELDS) + ".\n"
                    'A " - " part whose fields are all empty is left out, and so is [text in brackets]\n'
                    "with an empty field in it, as in {title}[ by {author}]."
                ),
                classes="note",
            )
            yield Checkbox(
                "Also rename books automatically after cleaning them", self.defaults.rename_after_clean, id="auto"
            )
            with VerticalScroll(id="rename-preview"):
                yield Static("", id="preview")
            with Horizontal(id="rename-buttons"):
                yield Button("Rename", id="go", variant="success")
                yield Button("Cancel", id="cancel")
        yield Footer()

    def on_mount(self) -> None:
        self.query_one(Input).focus()
        self.update_preview()

    def update_preview(self) -> None:
        """Show old -> new for each book (or what is wrong with the pattern)."""
        pattern = self.query_one(Input).value
        text = Text()
        try:
            check_pattern(pattern)
        except RenameError as e:
            self.ok = False
            text.append(str(e), style=style("sift-removed"))
        else:
            self.ok = True
            for p in self.paths[: self.SHOW]:
                name = new_name(p, pattern)
                text.append(shown_name(p))
                text.append(
                    f"\n  -> {book_stem(name)}\n" if name else "\n  (stays the same)\n",
                    style=style("sift-count") if name else "dim",
                )
            if len(self.paths) > self.SHOW:
                text.append(f"... and {len(self.paths) - self.SHOW} more", style="dim")
        self.query_one("#preview", Static).update(text)

    def on_input_changed(self, event: Input.Changed) -> None:
        self.update_preview()

    def action_rename(self) -> None:
        """Ctrl+S / Enter / Rename: close with the pattern if it is valid."""
        self.update_preview()
        if self.ok:
            self.dismiss((self.query_one(Input).value, self.query_one("#auto", Checkbox).value))

    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        self.action_rename()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        if event.button.id == "go":
            self.action_rename()
        else:
            self.action_cancel()
