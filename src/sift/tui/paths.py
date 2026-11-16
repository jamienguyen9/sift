"""Path completion for text inputs (folders, and optionally files with given extensions)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.suggester import Suggester
from textual.widgets import Input, Label

from sift.common.filenames import readable
from sift.tui.screens import DIALOG_CSS


def home_short(path: Path) -> str:
    """'/home/me/Books' -> '~/Books'."""
    try:
        text = "~/" + str(path.relative_to(Path.home()))
    except ValueError:
        text = str(path)
    return readable(text)


class PathSuggester(Suggester):
    """Suggest the rest of a folder (or matching file) name while typing; accept with the right arrow."""

    def __init__(self, extensions: tuple[str, ...] = ()) -> None:
        super().__init__(use_cache=False, case_sensitive=True)
        self.extensions = tuple(e.lower() for e in extensions)

    def _wanted(self, p: Path) -> bool:
        if p.name.startswith("."):
            return False
        return p.is_dir() or (bool(self.extensions) and p.suffix.lower() in self.extensions)

    async def get_suggestion(self, value: str) -> Optional[str]:
        """Complete the last part of the path with the first matching entry."""
        if not value:
            return None
        expanded = Path(os.path.expanduser(value))
        parent, part = (expanded, "") if value.endswith(("/", os.sep)) else (expanded.parent, expanded.name)
        try:
            entries = sorted((p for p in parent.iterdir() if self._wanted(p)), key=lambda p: p.name)
        except OSError:
            return None
        for p in entries:
            if p.name.startswith(part) and p.name != part:
                return value + p.name[len(part) :] + ("/" if p.is_dir() else "")
        return None


class PathScreen(ModalScreen[Optional[Path]]):
    """Ask for a folder (the books library, or your fonts)."""

    DEFAULT_CSS = "PathScreen { align: center middle; }" + DIALOG_CSS + "#error { color: $error; }"
    BINDINGS = [Binding("escape", "cancel", "Cancel")]

    def __init__(self, current: Optional[Path] = None, prompt: str = "Folder with your EPUB files:") -> None:
        super().__init__()
        self.current, self.prompt = current, prompt

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog", classes="modal-body") as box:
            box.border_title = "Choose a folder"
            yield Label(Text(self.prompt))
            yield Input(
                value=str(self.current) if self.current else "",
                placeholder="~/Books",
                suggester=PathSuggester(),
                id="path",
            )
            yield Label("", id="error")
            yield Label("Enter saves · Right arrow accepts a suggestion · Esc cancels")

    def on_mount(self) -> None:
        self.query_one(Input).focus()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        """Enter: accept the folder if it exists."""
        event.stop()
        folder = Path(os.path.expanduser(event.value.strip()))
        if not event.value.strip() or not folder.is_dir():
            self.query_one("#error", Label).update(Text(f"Not a folder: {event.value.strip() or '(empty)'}"))
            return
        self.dismiss(folder.resolve())

    def action_cancel(self) -> None:
        """Esc: close without changing the folder."""
        self.dismiss(None)
