"""The settings screen: your defaults for formats, e-readers, renaming and scanning."""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Optional

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import Footer, Input, Label, Select

from sift.common.textutil import normalize_lang, plural
from sift.detect.cache import cache_dir, clear_cache
from sift.device.reader import clean_folder, overlaps
from sift.files.rename import RenameError, check_pattern
from sift.files.settings import Defaults, get_library, settings_file
from sift.tui.paths import home_short
from sift.tui.screens import EditDialog
from sift.tui.theme import (
    DEFAULT_THEME,
    OUR_THEMES,
    available_themes,
    load_user_themes,
    themes_file,
    write_example,
)
from sift.tui.widgets import Button, Checkbox

# (field, checkbox label) in display order
CHECKBOXES = [
    ("repair_markup", "Repair page structure (when offered)"),
    ("send_to_kobo", "Copy to your e-reader after cleaning (or to the send folder)"),
    ("kobo_as_kepub", "Send EPUBs to a Kobo as KEPUB"),
    ("eject", "Eject the e-reader after sending"),
    ("rename_after_clean", "Rename books with the pattern below after cleaning"),
    ("spelling", "Check spelling"),
    ("cache", "Remember scans (reopening a book is instant)"),
    ("kobo_font_fix", "Kobo fix when installing fonts (kerning for KEPUB, safe names)"),
]


def _cache_size() -> str:
    try:
        files = list(cache_dir().glob("*.json.gz")) if cache_dir().is_dir() else []
        size = sum(f.stat().st_size for f in files)
    except OSError:  # a scan deleted meanwhile, or an unreadable folder
        return "unknown"
    return f"{plural(len(files), 'saved scan')}, {size / 1_000_000:.1f} MB"


def check_send_folder(text: str) -> str:
    """The send folder as typed, or ValueError: it must exist and stay out of the library."""
    text = text.strip()
    if not text:
        return ""
    folder = Path(text).expanduser()
    if not folder.is_absolute() or not folder.is_dir():
        raise ValueError(f"Send folder {text} is not a folder (give the full path, e.g. ~/Sync/Books).")
    library = get_library()
    if library is not None and overlaps(folder, library):
        raise ValueError("The send folder can't be the library folder, or inside it or around it.")
    return text


def check_downloads_folder(text: str) -> str:
    """The downloads folder as typed, or ValueError: it must exist and not be the library or inside it."""
    text = text.strip()
    if not text:
        return ""
    folder = Path(text).expanduser()
    if not folder.is_absolute() or not folder.is_dir():
        raise ValueError(f"Downloads folder {text} is not a folder (give the full path, e.g. ~/Downloads).")
    library = get_library()
    if library is not None and folder.resolve().is_relative_to(library.resolve()):
        raise ValueError("The downloads folder can't be the library folder or inside it.")
    return text


class SettingsScreen(EditDialog[Optional[Defaults]]):
    """Edit the saved defaults. Closes with the new Defaults, or None if cancelled."""

    DEFAULT_CSS = """
    SettingsScreen { align: center middle; }
    #settings { width: 90; height: 90%; padding: 0 1; }
    #settings-form { height: 1fr; }
    #settings-form Checkbox { margin-top: 1; }
    SettingsScreen .row { height: auto; margin-top: 1; }
    SettingsScreen .row Label { width: 26; }
    SettingsScreen .row Input, SettingsScreen .row Select { width: 1fr; }
    #settings-error { color: $error; height: auto; }
    #themes-path { margin-left: 26; text-wrap: nowrap; text-overflow: ellipsis; }
    #themes-row Button { margin: 0 1 0 0; }
    #settings-buttons { height: auto; margin-top: 1; align-horizontal: right; }
    #settings-buttons Button { margin-left: 1; }
    """
    BINDINGS = [Binding("ctrl+s", "save", "Save"), Binding("escape", "cancel", "Cancel")]

    def __init__(self, defaults: Defaults) -> None:
        super().__init__()
        self.defaults = defaults
        self.original_theme = ""  # restored on Cancel (the picker previews themes live)

    def compose(self) -> ComposeResult:
        d = self.defaults
        with Vertical(id="settings", classes="modal-body") as box:
            box.border_title = "Settings"
            yield Label("Used to pre-fill dialogs and for unattended cleaning.", classes="note")
            with VerticalScroll(id="settings-form"):
                with Horizontal(classes="row"):
                    yield Label("Theme")
                    names = available_themes()[0]
                    current = d.theme if d.theme in names else DEFAULT_THEME
                    yield Select([(n, n) for n in names], value=current, allow_blank=False, id="theme")
                with Horizontal(classes="row", id="themes-row"):
                    yield Label("Your own themes")
                    yield Button("Create example", id="create-themes")
                    yield Button("Reload", id="reload-themes")
                yield Label(Text(f"in {home_short(themes_file())}"), classes="note", id="themes-path")
                with Horizontal(classes="row"):
                    yield Label("Output format")
                    yield Select(
                        [("Ask each time", "ask"), ("EPUB", "epub"), ("KEPUB (Kobo)", "kepub")],
                        value=d.format,
                        allow_blank=False,
                        id="format",
                    )
                for name, label in CHECKBOXES:
                    yield Checkbox(label, value=getattr(d, name), id=name)
                with Horizontal(classes="row"):
                    yield Label("Folder on the reader")
                    yield Input(
                        value=d.kobo_folder, placeholder="empty = top of the drive (e.g. books)", id="kobo-folder"
                    )
                with Horizontal(classes="row"):
                    yield Label("Send folder")
                    yield Input(
                        value=d.send_folder, placeholder="used when no e-reader is plugged in", id="send-folder"
                    )
                yield Label(
                    "A synced folder (Syncthing, Dropbox, Calibre-Web), outside the library.",
                    classes="note",
                )
                with Horizontal(classes="row"):
                    yield Label("Downloads folder")
                    yield Input(value=d.downloads_folder, placeholder="empty = ~/Downloads", id="downloads-folder")
                with Horizontal(classes="row"):
                    yield Label("Rename pattern")
                    yield Input(
                        value=d.rename_pattern, placeholder="{author} - {series} {index} - {title}", id="rename"
                    )
                with Horizontal(classes="row"):
                    yield Label("Language")
                    yield Input(value=d.lang, placeholder="empty = each book's own (e.g. en-GB)", id="lang")
                with Horizontal(classes="row"):
                    yield Label("Jargon after N uses")
                    yield Input(value=str(d.spell_freq_ignore), id="freq")
                yield Label(
                    "Unknown words used this often with no close correction are treated as names or jargon (0 = off).",
                    classes="note",
                )
                with Horizontal(classes="row"):
                    yield Label(_cache_size(), id="cache-size")
                    yield Button("Clear saved scans", id="clear-cache")
                yield Label(Text(f"Saved in {settings_file()}"), classes="note")
            yield Label("", id="settings-error")
            with Horizontal(id="settings-buttons"):
                yield Button("Save", id="save", variant="success")
                yield Button("Cancel", id="cancel")
        yield Footer()

    def on_mount(self) -> None:
        self.original_theme = self.app.theme
        self.fill_themes()

    def fill_themes(self) -> None:
        """List every theme in the picker (re-reading themes.toml)."""
        for theme in OUR_THEMES + load_user_themes()[0]:
            self.app.register_theme(theme)
        names, problems = available_themes()
        names = [n for n in names if n in self.app.available_themes]
        picker = self.query_one("#theme", Select)
        picker.set_options([(n, n) for n in names])
        picker.value = self.app.theme if self.app.theme in names else names[0]
        if problems:
            self.query_one("#settings-error", Label).update("; ".join(problems))

    def on_select_changed(self, event: Select.Changed) -> None:
        """Picking a theme shows it straight away."""
        if event.select.id == "theme" and event.value != Select.BLANK and event.value != self.app.theme:
            self.app.theme = str(event.value)

    def collect(self) -> Defaults:
        """Read the form. Raises ValueError with a message for bad values."""
        # Start from current settings so values set elsewhere (fonts folder) stay.
        d = dataclasses.replace(self.defaults, format=str(self.query_one("#format", Select).value))
        d.theme = str(self.query_one("#theme", Select).value)
        for name, _ in CHECKBOXES:
            setattr(d, name, self.query_one(f"#{name}", Checkbox).value)
        folder = self.query_one("#kobo-folder", Input).value.replace("\\", "/")
        d.kobo_folder = clean_folder(folder)
        if d.kobo_folder != "/".join(p.strip() for p in folder.split("/") if p.strip()):
            raise ValueError("Folder on the reader can't use '..', hidden folders or characters a reader can't store.")
        d.send_folder = check_send_folder(self.query_one("#send-folder", Input).value)
        d.downloads_folder = check_downloads_folder(self.query_one("#downloads-folder", Input).value)
        d.rename_pattern = self.query_one("#rename", Input).value.strip()
        if d.rename_pattern:
            check_pattern(d.rename_pattern)
        lang = self.query_one("#lang", Input).value.strip()
        d.lang = normalize_lang(lang)
        if lang and not d.lang:
            raise ValueError("Language must be a code like en, en-US or fr (or empty).")
        freq = self.query_one("#freq", Input).value.strip()
        if not freq.isdigit():
            raise ValueError("Jargon after N uses must be a whole number (0 = off).")
        d.spell_freq_ignore = int(freq)
        return d

    def action_save(self) -> None:
        """Ctrl+S / Save."""
        try:
            self.dismiss(self.collect())
        except (ValueError, RenameError) as e:
            self.query_one("#settings-error", Label).update(Text(str(e)))

    def discard(self) -> None:
        """Close without saving (and go back to the theme you had)."""
        if self.original_theme and self.app.theme != self.original_theme:
            self.app.theme = self.original_theme
        self.dismiss(None)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        if event.button.id == "create-themes":
            existed = themes_file().exists()
            path = write_example()
            self.fill_themes()
            self.notify(f"{path} already exists." if existed else f"Created {path} with two example themes.")
        elif event.button.id == "reload-themes":
            self.fill_themes()
            self.notify("Themes reloaded.")
        elif event.button.id == "clear-cache":
            n = clear_cache()
            self.query_one("#cache-size", Label).update(_cache_size())
            self.notify(f"Deleted {plural(n, 'saved scan')}.")
        elif event.button.id == "save":
            self.action_save()
        else:
            self.action_cancel()
