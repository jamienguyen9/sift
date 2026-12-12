"""The metadata editor form (title, authors, series, tags, description, cover)."""

from __future__ import annotations

from typing import Optional

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Footer, Input, Label, TextArea

from sift.epub.metadata import AUTHOR_SEP, BookMeta, MetadataError, validate, with_changes
from sift.tui.base import SiftApp
from sift.tui.paths import PathSuggester
from sift.tui.theme import setup_theme
from sift.tui.widgets import Button

# (field key, label, hint) for the one-line inputs, in display order
FIELDS = [
    ("title", "Title", ""),
    ("authors", "Authors", f'separate several with "{AUTHOR_SEP.strip()}"'),
    ("series", "Series", ""),
    ("series_index", "Series number", "e.g. 3 or 2.5"),
    ("language", "Language", "e.g. en, en-US, fr"),
    ("publisher", "Publisher", ""),
    ("date", "Published", "YYYY, YYYY-MM or YYYY-MM-DD"),
    ("tags", "Tags", "separate with commas"),
]


def form_values(meta: BookMeta) -> dict[str, str]:
    """BookMeta -> the text shown in each input."""
    values = {k: getattr(meta, k, "") for k, _, _ in FIELDS if k not in ("authors", "tags")}
    values["authors"] = AUTHOR_SEP.join(meta.authors)
    values["tags"] = ", ".join(meta.subjects)
    return values


class MetadataScreen(ModalScreen[Optional[BookMeta]]):
    """Edit a book's metadata. Closes with the new BookMeta, or None if cancelled."""

    DEFAULT_CSS = """
    MetadataScreen { align: center top; }
    #meta-dialog { width: 90; height: 1fr; max-height: 40; margin: 2 0 1 0; padding: 0 1; }
    #meta-form { height: 1fr; }
    MetadataScreen .row { height: auto; }
    MetadataScreen .row Label.name { width: 15; }
    MetadataScreen .row Input { width: 1fr; }
    MetadataScreen .hint { padding-left: 15; }
    #description { height: 4; width: 1fr; background: $surface; }
    #meta-error { color: $error; height: auto; }
    #meta-buttons { height: auto; margin-top: 1; align-horizontal: right; }
    #meta-buttons Button { margin-left: 1; }
    """
    BINDINGS = [Binding("ctrl+s", "save", "Save"), Binding("escape", "cancel", "Cancel")]

    def __init__(self, meta: BookMeta, name: str = "") -> None:
        super().__init__()
        self.meta, self.book_name = meta, name

    def compose(self) -> ComposeResult:
        values = form_values(self.meta)
        with Vertical(id="meta-dialog", classes="modal-body") as box:
            box.border_title = Text(f"Edit metadata · {self.book_name}") if self.book_name else "Edit metadata"
            with VerticalScroll(id="meta-form"):
                for key, label, hint in FIELDS:
                    with Horizontal(classes="row"):
                        yield Label(label, classes="name")
                        yield Input(value=values[key], id=f"f-{key}")
                    if hint:
                        yield Label(hint, classes="hint")
                with Horizontal(classes="row"):
                    yield Label("Description", classes="name")
                    yield TextArea(self.meta.description, id="description", soft_wrap=True)
                with Horizontal(classes="row"):
                    yield Label("New cover", classes="name")
                    yield Input(
                        placeholder="path to a JPEG/PNG image (leave empty to keep)",
                        id="f-cover",
                        suggester=PathSuggester((".jpg", ".jpeg", ".png", ".gif")),
                    )
                yield Label(Text(f"Current cover: {self.meta.cover or '(none)'}"), classes="hint")
                yield Label(Text(f"Identifier: {self.meta.identifier or '(none)'} (not editable)"), classes="hint")
            yield Label("", id="meta-error")
            with Horizontal(id="meta-buttons"):
                yield Button("Save", id="save", variant="success")
                yield Button("Cancel", id="cancel")

    def on_mount(self) -> None:
        self.query_one("#f-title", Input).focus()

    def collect(self) -> BookMeta:
        """Read the form into a new BookMeta (not yet validated)."""
        values = {key: self.query_one(f"#f-{key}", Input).value for key, _, _ in FIELDS}
        values["cover"] = self.query_one("#f-cover", Input).value.strip()
        meta = with_changes(self.meta, values)
        meta.description = self.query_one("#description", TextArea).text
        return meta

    def action_save(self) -> None:
        """Ctrl+S / Save: check the values and close with them."""
        meta = self.collect()
        try:
            validate(meta, self.meta)
        except MetadataError as e:
            self.query_one("#meta-error", Label).update(Text(str(e)))
            return
        self.dismiss(meta)

    def action_cancel(self) -> None:
        """Esc / Cancel: close without changes."""
        self.dismiss(None)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        """Enter in any field saves, like Ctrl+S."""
        event.stop()
        self.action_save()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        if event.button.id == "save":
            self.action_save()
        else:
            self.action_cancel()


class MetadataApp(SiftApp[Optional[BookMeta]]):
    """Stand-alone editor for `sift book.epub --meta`."""

    def __init__(self, meta: BookMeta, name: str) -> None:
        super().__init__()
        self.meta, self.book_name = meta, name

    def compose(self) -> ComposeResult:
        yield Footer()

    def on_mount(self) -> None:
        for problem in setup_theme(self):
            self.notify(problem, severity="warning", timeout=10)
        self.title = f"Sift · {self.book_name}"
        self.push_screen(MetadataScreen(self.meta, self.book_name), self.exit)
