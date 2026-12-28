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
    """Ask for a folder (the books library, or your fonts), or with want_file an EPUB file."""

    DEFAULT_CSS = "PathScreen { align: center middle; }" + DIALOG_CSS + "#error { color: $error; }"
    BINDINGS = [Binding("escape", "cancel", "Cancel")]

    def __init__(
        self,
        current: Optional[Path] = None,
        prompt: str = "Folder with your EPUB files:",
        want_file: bool = False,
        note: str = "",  # what choosing means
    ) -> None:
        super().__init__()
        self.current, self.prompt, self.want_file, self.note = current, prompt, want_file, note

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog", classes="modal-body") as box:
            box.border_title = "Choose a book" if self.want_file else "Choose a folder"
            yield Label(Text(self.prompt))
            if self.note:
                yield Label(Text(self.note))
            yield Input(
                value=str(self.current) if self.current else "",
                placeholder="~/Books",
                suggester=PathSuggester((".epub",) if self.want_file else ()),
                id="path",
            )
            yield Label("", id="error")
            yield Label("Enter saves · Right arrow accepts a suggestion · Esc cancels")

    def on_mount(self) -> None:
        self.query_one(Input).focus()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        """Enter: accept the folder (or EPUB file) if it exists."""
        event.stop()
        path = Path(os.path.expanduser(event.value.strip()))
        if self.want_file:
            ok, what = path.is_file() and path.name.lower().endswith(".epub"), "Not an EPUB file"
        else:
            ok, what = path.is_dir(), "Not a folder"
        if not event.value.strip():
            kind = "an EPUB file's" if self.want_file else "a folder's"
            self.query_one("#error", Label).update(Text(f"Type {kind} path first, e.g. ~/Books."))
            return
        if not ok:
            self.query_one("#error", Label).update(Text(f"{what}: {event.value.strip()}"))
            return
        self.dismiss(path.resolve())

    def action_cancel(self) -> None:
        """Esc: close without changing the folder."""
        self.dismiss(None)
