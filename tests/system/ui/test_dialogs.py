"""Every editing dialog behaves the same: its own keys, Esc asks before throwing edits away."""

from __future__ import annotations

import pytest
from textual.widgets import Input, TextArea

from samples import make_part_epub
from sift.tui.join import JoinScreen
from sift.tui.library import LibraryApp
from sift.tui.metadata import MetadataScreen
from sift.tui.rename import RenameScreen
from sift.tui.rules import RulesScreen
from sift.tui.screens import ConfirmScreen, EditScreen
from sift.tui.settings import SettingsScreen
from sift.tui.split import SplitScreen
from uihelp import screen_text, settle


def library(tmp_path):
    make_part_epub(tmp_path / "Long Road.epub", 1, 3)
    make_part_epub(tmp_path / "Long Road 2.epub", 4, 6)
    return LibraryApp(tmp_path)


@pytest.mark.parametrize(
    "keys, dialog, field, verb",
    [
        (("m",), MetadataScreen, "#f-title", "Save"),
        (("s",), SettingsScreen, "#kobo-folder", "Save"),
        (("v",), SplitScreen, "#pattern", "Split"),
        (("n",), RenameScreen, "#pattern", "Rename"),
        (("a", "j"), JoinScreen, "#join-title", "Join"),
    ],
)
async def test_esc_asks_before_throwing_edits_away(tmp_path, keys, dialog, field, verb):
    app = library(tmp_path)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()

        async def open_with(*pressed):
            await pilot.press(*pressed)
            await settle(pilot)
            assert isinstance(app.screen, dialog)

        async def press(key):
            await pilot.press(key)
            await pilot.pause()

        await open_with(*keys)
        footer = screen_text(app).splitlines()[-1]
        assert verb in footer and "Cancel" in footer and "Clean" not in footer
        await press("escape")  # nothing changed: no question
        assert not isinstance(app.screen, (dialog, ConfirmScreen))

        await open_with(keys[-1])
        app.screen.query_one(field, Input).value += " x"
        await press("escape")
        assert isinstance(app.screen, ConfirmScreen)
        await press("escape")  # keep editing
        assert isinstance(app.screen, dialog) and app.screen.query_one(field, Input).value.endswith(" x")
        await press("escape")
        await pilot.click("#yes")
        await pilot.pause()
        assert not isinstance(app.screen, (dialog, ConfirmScreen))


async def test_editing_a_fix_asks_too_and_ctrl_s_saves(tmp_path):
    app = library(tmp_path)
    got = []
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        app.push_screen(EditScreen("Replace with:", "teh"), got.append)
        await pilot.pause()
        await pilot.press("end", "x", "escape")
        await pilot.pause()
        assert isinstance(app.screen, ConfirmScreen) and not got
        await pilot.press("escape", "ctrl+s")
        await pilot.pause()
        assert got == ["tehx"]


async def test_rules_editor_tab_moves_on_and_one_esc_closes(tmp_path):
    app = library(tmp_path)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        await pilot.press("u")
        await pilot.pause()
        editor = app.screen.query_one("#editor", TextArea)
        await pilot.press("tab")
        assert not editor.has_focus
        editor.focus()
        await pilot.press("escape")
        await pilot.pause()
        assert not isinstance(app.screen, RulesScreen)

        await pilot.press("u")
        await pilot.pause()
        await pilot.press("x", "escape")  # typed into the editor
        await pilot.pause()
        assert isinstance(app.screen, ConfirmScreen)
