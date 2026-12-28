"""Screens for individual features: the rules editor, Kobo fonts, settings and the format dialog."""

from __future__ import annotations

from pathlib import Path

import pytest
from textual.app import App
from textual.widgets import Checkbox, Input, Label, Select

from font_samples import make_family
from samples import HEAD, TAIL, make_epub
from sift.clean.rules import EXAMPLE, rules_file
from sift.device.reader import KOBO_ENV, Reader
from sift.files.settings import Defaults, load_defaults
from sift.tui.screens import FormatScreen
from sift.tui.settings import SettingsScreen

STORY = (
    HEAD
    + """
<h1>Chapter 1 [TL Note: draft]</h1>
<p>He nodded [TL Note: a pun on his name] and left.</p>
<p>Please support the translator on our site!</p>
<p>Please support the translator. Then the rain began.</p>
<p>The Gu master smiled. A Gu master knows. Guard the gate.</p>
<p>Colour and favour.</p>
"""
    + TAIL
)


RULES = """
[[rule]]
name = "TL notes"
find = '\\s*\\[TL Note:[^\\]]*\\]'
regex = true
titles = true

[[rule]]
name = "Support line"
find = 'please support the translators?[^.!?]*[.!?]'
regex = true
ignore_case = true
remove_paragraph = true

[[rule]]
name = "Gu Master"
find = "Gu master"
replace = "Gu Master"
selected = false
books = ["T*"]

[[rule]]
name = "Not this book"
find = "Colour"
replace = "Color"
books = ["Shadow*"]
"""


async def test_rules_editor(tmp_path):
    from textual.widgets import Input, Static, TextArea

    from sift.tui.library import LibraryApp
    from sift.tui.rules import RulesScreen

    lib = tmp_path / "Books"
    lib.mkdir()
    make_epub(lib / "Story.epub", ch1=STORY)
    app = LibraryApp(lib)
    async with app.run_test(size=(140, 40)) as pilot:
        await pilot.pause()
        await pilot.press("u")
        await pilot.pause()
        screen = app.screen
        assert isinstance(screen, RulesScreen)
        editor = screen.query_one("#editor", TextArea)
        assert editor.text == EXAMPLE and not rules_file().exists()  # example shown, nothing saved yet
        editor.text = RULES + '\n[[rule]]\nname = "Broken"\nfind = "("\nregex = true\n'
        await pilot.pause()
        status = str(screen.query_one("#status", Static).render())
        assert "TL notes" in status and 'rule 5 ("Broken")' in status
        screen.query_one("#sample", Input).value = "He nodded [TL Note: x] and left."
        await pilot.pause()
        assert "He nodded and left." in str(screen.query_one("#result", Static).render())
        await pilot.press("ctrl+t")
        await app.workers.wait_for_complete()
        await pilot.pause()
        counts = str(screen.query_one("#book-result", Static).render())
        assert "TL notes  2 matches" in counts and "Not this book  not for this book" in counts
        await pilot.press("escape")  # unsaved: it asks, Esc again keeps editing
        await pilot.pause()
        assert app.screen is not screen
        await pilot.press("escape")
        await pilot.pause()
        assert app.screen is screen
        await pilot.press("ctrl+s")
        await pilot.pause()
        assert rules_file().read_text().startswith(RULES)
        await pilot.press("escape")
        await pilot.pause()
        assert not isinstance(app.screen, RulesScreen)


@pytest.fixture()
def kobo(tmp_path, monkeypatch):
    root = tmp_path / "KOBOeReader"
    (root / ".kobo").mkdir(parents=True)
    monkeypatch.setenv(KOBO_ENV, str(root))
    return Reader(root, root.name)


async def test_fonts_screen_install_and_remove(tmp_path, kobo, monkeypatch):
    from textual.widgets import Checkbox, DataTable, Input

    from sift.tui import fonts as fonts_ui
    from sift.tui.fonts import ConfirmScreen, FontsScreen
    from sift.tui.library import LibraryApp
    from sift.tui.paths import PathScreen

    make_family(tmp_path / "MyFonts")
    (tmp_path / "Books").mkdir()
    ejected = []
    monkeypatch.setattr(fonts_ui, "eject", lambda k: ejected.append(k) or (True, "ejected"))
    app = LibraryApp(tmp_path / "Books")
    async with app.run_test(size=(140, 40)) as pilot:
        await pilot.pause()
        await pilot.press("f")
        await pilot.pause()
        assert isinstance(app.screen, PathScreen)  # no fonts folder yet: asks for one
        app.screen.query_one(Input).value = str(tmp_path / "MyFonts")
        await pilot.press("enter")
        await pilot.pause()
        screen = app.screen
        assert isinstance(screen, FontsScreen)
        local = screen.query_one("#local", DataTable)
        assert [str(c) for c in local.get_row_at(0)[:3]] == ["Test Serif", "R I B BI", "GPOS"]
        screen.query_one("#eject", Checkbox).value = True
        await pilot.press("i")
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert sorted(p.name for p in (kobo.root / "fonts").iterdir())[0] == "KFTestSerif-Bold.ttf"
        assert local.get_row_at(0)[3] == "yes" and len(ejected) == 1
        device = screen.query_one("#device", DataTable)
        assert [str(c) for c in device.get_row_at(0)[:2]] == ["KF Test Serif", "4"]
        await pilot.press("d")
        await pilot.pause()
        assert isinstance(app.screen, ConfirmScreen)
        await pilot.click("#yes")
        await pilot.pause()
        assert not list((kobo.root / "fonts").iterdir()) and device.row_count == 0
        await pilot.press("escape")
        await pilot.pause()
        assert not isinstance(app.screen, FontsScreen)
    d = load_defaults()
    assert d.fonts_folder == str((tmp_path / "MyFonts").resolve()) and d.eject is True


class Host(App):
    """Opens one screen and keeps its result."""

    def __init__(self, screen):
        super().__init__()
        self.screen_to_show, self.result = screen, "unset"

    def on_mount(self):
        self.push_screen(self.screen_to_show, lambda r: setattr(self, "result", r))


async def test_format_dialog_uses_defaults():
    d = Defaults(format="kepub", repair_markup=False, send_to_kobo=False)
    app = Host(FormatScreen(3, markup="2 problems", target=Reader(Path("/KOBO"), "KOBO"), defaults=d))
    async with app.run_test() as pilot:
        await pilot.pause()
        assert not app.screen.query_one("#repair", Checkbox).value
        assert not app.screen.query_one("#send-copy", Checkbox).value
        await pilot.press("enter")  # the focused button is your usual format
        await pilot.pause()
    assert app.result == ("kepub", False, False)


async def test_settings_screen(tmp_path):
    app = Host(SettingsScreen(Defaults()))
    async with app.run_test(size=(120, 50)) as pilot:
        await pilot.pause()
        s = app.screen
        s.query_one("#format", Select).value = "kepub"
        s.query_one("#eject", Checkbox).value = False
        s.query_one("#freq", Input).value = "abc"
        await pilot.press("ctrl+s")
        await pilot.pause()
        assert "whole number" in str(s.query_one("#settings-error", Label).render())
        s.query_one("#freq", Input).value = "7"
        s.query_one("#rename", Input).value = "{author}"
        await pilot.press("ctrl+s")
        await pilot.pause()
        assert "needs" in str(s.query_one("#settings-error", Label).render())
        s.query_one("#rename", Input).value = "{author} - {title}"
        s.query_one("#lang", Input).value = "en_gb"
        s.query_one("#kobo-folder", Input).value = " books "
        await pilot.press("ctrl+s")
        await pilot.pause()
    d = app.result
    assert d.kobo_folder == "books"
    assert (d.format, d.eject, d.spell_freq_ignore, d.rename_pattern, d.lang) == (
        "kepub",
        False,
        7,
        "{author} - {title}",
        "en-GB",
    )


async def test_settings_refuse_a_kobo_folder_they_would_change(tmp_path):
    app = Host(SettingsScreen(Defaults()))
    async with app.run_test(size=(120, 50)) as pilot:
        await pilot.pause()
        s = app.screen
        s.query_one("#kobo-folder", Input).value = "../.hidden"
        await pilot.press("ctrl+s")
        await pilot.pause()
        assert "can't use" in str(s.query_one("#settings-error", Label).render())
        s.query_one("#kobo-folder", Input).value = "books/novels/"
        await pilot.press("ctrl+s")
        await pilot.pause()
    assert app.result.kobo_folder == "books/novels"
