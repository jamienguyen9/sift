"""Saved defaults and the dialogs that use them."""

from __future__ import annotations

import json

from textual.app import App
from textual.widgets import Checkbox, Input, Label, Select

from sift.files.settings import Defaults, load_defaults, save_defaults, settings_file
from sift.tui.screens import FormatScreen
from sift.tui.settings import SettingsScreen


def test_defaults_round_trip_and_bad_values():
    assert load_defaults() == Defaults()
    save_defaults(Defaults(format="kepub", spell_freq_ignore=3, rename_pattern="{title}"))
    d = load_defaults()
    assert (d.format, d.spell_freq_ignore, d.rename_pattern) == ("kepub", 3, "{title}")
    data = json.loads(settings_file().read_text())
    data["defaults"].update(format="pdf", cache="yes", spell_freq_ignore=True, unknown=1)
    settings_file().write_text(json.dumps(data))
    d = load_defaults()  # bad values fall back, good ones stay
    assert (d.format, d.cache, d.spell_freq_ignore, d.rename_pattern) == ("ask", True, 5, "{title}")


class Host(App):
    """Opens one screen and keeps its result."""

    def __init__(self, screen):
        super().__init__()
        self.screen_to_show, self.result = screen, "unset"

    def on_mount(self):
        self.push_screen(self.screen_to_show, lambda r: setattr(self, "result", r))


async def test_format_dialog_uses_defaults():
    d = Defaults(format="kepub", repair_markup=False, send_to_kobo=False)
    app = Host(FormatScreen(3, markup="2 problems", kobo_name="KOBO", defaults=d))
    async with app.run_test() as pilot:
        await pilot.pause()
        assert not app.screen.query_one("#repair", Checkbox).value
        assert not app.screen.query_one("#send-kobo", Checkbox).value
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


def test_hand_edited_settings_with_wrong_types(tmp_path):
    from sift.files.settings import get_library

    settings_file().parent.mkdir(parents=True, exist_ok=True)
    settings_file().write_text(json.dumps({"library": 7, "defaults": {"spell_freq_ignore": -5, "theme": 5}}))
    assert get_library() is None  # used to raise TypeError at startup
    d = load_defaults()
    assert d.spell_freq_ignore == 0 and d.theme == "galaxy"


def test_unwritable_settings_are_reported_not_fatal():
    settings_file().mkdir(parents=True)  # a folder where the file should be
    problem = save_defaults(Defaults(theme="nord"))
    assert problem and "Could not save settings" in problem
