"""The Fonts screen: fonts in your folder on the left, fonts on the Kobo on the right."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import DataTable, Footer, Label, Static

from sift.device.fonts import (
    SLOTS,
    DeviceFamily,
    FontError,
    FontFamily,
    device_fonts,
    install,
    prepare,
    read_fonts,
    remove,
)
from sift.device.reader import Reader, eject, find_kobo
from sift.files.settings import Defaults, update_defaults
from sift.session import Level
from sift.tui.paths import PathScreen
from sift.tui.screens import ConfirmScreen
from sift.tui.widgets import Checkbox

STYLE_LETTERS = {"Regular": "R", "Italic": "I", "Bold": "B", "BoldItalic": "BI"}


class FontsScreen(ModalScreen[None]):
    """Install font families on the Kobo (with the Kobo fix) and remove old ones."""

    DEFAULT_CSS = """
    FontsScreen { align: center middle; }
    #fonts { width: 96%; height: 1fr; margin: 1 0 0 0; padding: 0 1; }
    #fonts-body { height: 1fr; }
    #local { width: 1fr; height: 1fr; }
    #device { width: 44; height: 1fr; }
    #detail { height: 4; color: $text-muted; }
    #fonts-options { height: auto; }
    #fonts-options Checkbox { border: none; height: 1; margin-right: 2; }
    """
    BINDINGS = [
        Binding("i", "install", "Install on Kobo"),
        Binding("d", "remove", "Remove from Kobo"),
        Binding("c", "change_folder", "Fonts folder"),
        Binding("r", "reload", "Reload"),
        Binding("escape", "close", "Close"),
    ]

    def __init__(self, defaults: Defaults) -> None:
        super().__init__()
        self.defaults = defaults
        self.families: list[FontFamily] = []
        self.on_device: list[DeviceFamily] = []
        self.kobo: Optional[Reader] = None
        self.busy = False

    def compose(self) -> ComposeResult:
        with Vertical(id="fonts", classes="modal-body") as box:
            box.border_title = "Fonts for your Kobo"
            yield Label("Fonts can be .ttf, .otf, .woff, .woff2 or .zip downloads.", classes="note")
            with Horizontal(id="fonts-body"):
                yield DataTable(id="local", classes="section", cursor_type="row", zebra_stripes=True)
                yield DataTable(id="device", classes="section", cursor_type="row", zebra_stripes=True)
            yield Static("", id="detail")
            with Horizontal(id="fonts-options"):
                yield Checkbox("Kobo fix (kerning for KEPUB, Kobo-safe name)", self.defaults.kobo_font_fix, id="fix")
                yield Checkbox("Eject the Kobo when done", self.defaults.eject, id="eject")
            yield Label(
                "Replaced a font that was already on the Kobo? Restart the Kobo to see the new one.", classes="note"
            )
        yield Footer()  # this screen's keys: i, d, c, r, Esc

    def on_mount(self) -> None:
        self.query_one("#local", DataTable).add_columns("Family", "Styles", "Kerning", "On Kobo")
        self.query_one("#device", DataTable).add_columns("Family", "Files", "Size")
        self.action_reload()
        if not self.defaults.fonts_folder:
            self.action_change_folder()

    # Loading

    def action_reload(self) -> None:
        """r: read the fonts folder and the Kobo again."""
        folder = Path(self.defaults.fonts_folder) if self.defaults.fonts_folder else None
        local = self.query_one("#local", DataTable)
        local.border_title = "Your fonts"
        local.border_subtitle = Text(str(folder)) if folder else "no folder yet: press c"
        problems: list[str] = []
        self.families = []
        if folder and folder.is_dir():
            self.families, problems = read_fonts([folder])
        self.kobo = find_kobo()
        self.on_device = device_fonts(self.kobo) if self.kobo else []
        self.show_tables()
        if problems:
            self.notify("Skipped: " + "; ".join(problems[:5]), severity="warning", timeout=10)

    def show_tables(self) -> None:
        installed = {d.name for d in self.on_device}
        local = self.query_one("#local", DataTable)
        local.clear()
        for f in self.families:
            styles = " ".join(STYLE_LETTERS[s] for s in SLOTS if s in f.pick()) or "-"
            on_kobo = "yes" if {f.name, "KF " + f.name} & installed else ""
            local.add_row(Text(f.name), styles, f.kerning, on_kobo, key=f.name)
        device = self.query_one("#device", DataTable)
        device.clear()
        for d in self.on_device:
            device.add_row(Text(d.name), str(len(d.files)), f"{d.size / 1000:.0f} KB", key=d.name)
        device.border_title = Text(f"On {self.kobo.name}") if self.kobo else "Kobo"
        device.border_subtitle = "" if self.kobo else "not connected: plug in, tap Connect, press r"
        self.show_detail()

    def _family(self) -> Optional[FontFamily]:
        table = self.query_one("#local", DataTable)
        if not table.row_count:
            return None
        key = table.coordinate_to_cell_key(table.cursor_coordinate).row_key.value
        return next((f for f in self.families if f.name == key), None)

    def show_detail(self) -> None:
        f = self._family()
        if f is None:
            text = "No fonts found. Put font files or .zip downloads in the folder, or press c to choose another."
        else:
            picks = ", ".join(f"{slot}: {face.source.split('/')[-1]}" for slot, face in f.pick().items())
            text = picks + ("\n" + "; ".join(f.notes()) if f.notes() else "")
        self.query_one("#detail", Static).update(Text(text))

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        if event.data_table.id == "local":
            self.show_detail()

    # Folder

    def action_change_folder(self) -> None:
        """c: choose the folder with your fonts (remembered)."""
        current = Path(self.defaults.fonts_folder) if self.defaults.fonts_folder else None
        self.app.push_screen(PathScreen(current, "Folder with your font files or .zip downloads:"), self._folder)

    def _folder(self, folder: Optional[Path]) -> None:
        if folder is not None:
            self.defaults.fonts_folder = str(folder)
            update_defaults(fonts_folder=str(folder))
            self.action_reload()

    # Install and remove

    def _remember_options(self) -> tuple[bool, bool]:
        fix, eject_after = self.query_one("#fix", Checkbox).value, self.query_one("#eject", Checkbox).value
        if (fix, eject_after) != (self.defaults.kobo_font_fix, self.defaults.eject):
            self.defaults.kobo_font_fix, self.defaults.eject = fix, eject_after
            update_defaults(kobo_font_fix=fix, eject=eject_after)
        return fix, eject_after

    def _can_use_kobo(self) -> bool:
        if self.busy:
            self.notify("Still working. Please wait.", severity="warning")
            return False
        self.kobo = find_kobo()
        if self.kobo is None:
            self.notify("No Kobo found. Plug it in, tap Connect on the Kobo, then try again.", severity="warning")
            return False
        return True

    def action_install(self) -> None:
        """i: prepare the highlighted family and copy it to the Kobo."""
        family = self._family()
        if family is None or not self._can_use_kobo() or self.kobo is None:
            return
        fix, eject_after = self._remember_options()
        self.busy = True
        self.notify(f"Installing {family.name}...")
        self._install(self.kobo, family, fix, eject_after)

    @work(thread=True, exclusive=True, group="fonts")
    def _install(self, kobo: Reader, family: FontFamily, fix: bool, eject_after: bool) -> None:
        """Runs in the background: variable fonts take a moment to turn into static ones."""
        try:
            prepared = prepare(family, kobo_fix=fix)
            written, replaced = install(kobo, prepared)
        except (FontError, OSError) as e:
            self.app.call_from_thread(self._done, f"Could not install {family.name}: {e}", "error")
            return
        except Exception as e:  # never leave the screen stuck on "still working"
            self.app.call_from_thread(self._done, f"Could not install {family.name}: {e!r}", "error")
            return
        message = f'Installed "{prepared.name}" ({len(written)} files). ' + " ".join(
            n.capitalize() + "." for n in prepared.notes
        )
        if replaced:
            message += " It replaced an older version: restart the Kobo so it notices."
        severity: Level = "information"
        if eject_after:
            ok, note = eject(kobo)
            message += " " + note
            severity = "information" if ok else "warning"
        self.app.call_from_thread(self._done, message, severity)

    def action_remove(self) -> None:
        """d: delete the highlighted family from the Kobo (asks first)."""
        table = self.query_one("#device", DataTable)
        if not table.row_count or not self._can_use_kobo():
            return
        key = table.coordinate_to_cell_key(table.cursor_coordinate).row_key.value
        family = next((d for d in self.on_device if d.name == key), None)
        if family is None:
            return
        files = ", ".join(f.name for f in family.files)
        self.app.push_screen(
            ConfirmScreen(f'Remove "{family.name}" from the Kobo?\n{files}'),
            lambda yes: self._remove(family) if yes else None,
        )

    def _remove(self, family: DeviceFamily) -> None:
        try:
            remove(family)
        except OSError as e:
            self.notify(f'Could not remove "{family.name}": {e}', severity="error")
        else:
            self.notify(f'Removed "{family.name}" from the Kobo.')
        self.action_reload()

    def _done(self, message: str, severity: Level) -> None:
        self.busy = False
        self.notify(message, severity=severity, timeout=12)
        self.action_reload()

    def action_close(self) -> None:
        """Esc: back to the library (waits for an install to finish)."""
        if self.busy:
            self.notify("Still installing. Please wait.", severity="warning")
            return
        self._remember_options()
        self.dismiss(None)
