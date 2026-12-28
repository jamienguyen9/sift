"""Colour themes: themes.toml, choosing and remembering a theme, and theme-aware colours."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from textual.app import App
from textual.widgets import Select

from samples import CH1, make_epub
from sift import cli
from sift.files.settings import Defaults, load_defaults, save_defaults, settings_file
from sift.tui import theme
from sift.tui.library import LibraryApp
from sift.tui.settings import SettingsScreen
from sift.tui.theme import EXAMPLE, STYLES, load_user_themes, setup_theme, style, themes_file, write_example
from uihelp import messages, settle


@pytest.fixture(autouse=True)
def no_override(monkeypatch):
    monkeypatch.setattr(theme, "OVERRIDE", None)
    STYLES.clear()


class Plain(App):
    """A bare app that sets up themes like the real ones do."""

    def on_mount(self):
        self.problems = setup_theme(self)


def test_example_file_loads():
    path = write_example()
    themes, problems = load_user_themes()
    assert problems == [] and [t.name for t in themes] == ["sepia", "midnight"]
    assert themes[0].dark is False and themes[0].variables["sift-removed"] == "#a52a2a"
    path.write_text('[mine]\nprimary = "red"\n')
    assert write_example().read_text() != EXAMPLE  # never overwrites your file


def test_bad_themes_are_reported_and_skipped():
    themes_file().parent.mkdir(parents=True, exist_ok=True)
    themes_file().write_text(
        """
[good]
primary = "#123456"
[no-primary]
background = "#000000"
[bad-colour]
primary = "not-a-colour"
[typo]
primray = "#ffffff"
[bad-role]
primary = "#123456"
variables = { sift-added = "greenish" }
"""
    )
    themes, problems = load_user_themes()
    assert [t.name for t in themes] == ["good"]
    assert len(problems) == 4
    assert any("needs at least primary" in p for p in problems)
    assert any('"not-a-colour" is not a colour' in p for p in problems)
    assert any("unknown setting(s): primray" in p for p in problems)
    themes_file().write_text("[broken")
    assert load_user_themes()[0] == [] and "themes.toml" in load_user_themes()[1][0]


async def test_saved_theme_is_used_and_changes_are_remembered():
    write_example()
    save_defaults(Defaults(theme="sepia"))
    app = Plain()
    async with app.run_test() as pilot:
        await pilot.pause()
        assert app.theme == "sepia" and app.problems == []
        assert style("sift-removed", "bold") == "bold #a52a2a"  # from the theme's variables
        app.theme = "lantern"  # e.g. picked with Ctrl+P
        await pilot.pause()
        assert load_defaults().theme == "lantern"
        assert STYLES["sift-added"] == "#B3D68A"  # falls back to the theme's success colour


async def test_missing_theme_falls_back(monkeypatch):
    save_defaults(Defaults(theme="deleted-theme"))
    app = Plain()
    async with app.run_test() as pilot:
        await pilot.pause()
        assert app.theme == "galaxy" and "not found" in app.problems[0]
    monkeypatch.setattr(theme, "OVERRIDE", "nord")  # --theme: used, but not saved
    app = Plain()
    async with app.run_test() as pilot:
        await pilot.pause()
        app.theme = "dracula"
        await pilot.pause()
    assert load_defaults().theme == "deleted-theme"


async def test_settings_previews_and_cancel_restores():
    app = Plain()
    async with app.run_test(size=(120, 50)) as pilot:
        await pilot.pause()
        app.push_screen(SettingsScreen(load_defaults()))
        await pilot.pause()
        picker = app.screen.query_one("#theme", Select)
        assert "neon-reef" in [v for _, v in picker._options]
        picker.value = "neon-reef"
        await pilot.pause()
        assert app.theme == "neon-reef"  # live preview
        await pilot.press("escape")
        await pilot.pause()
        await pilot.click("#yes")  # it asks before throwing the pick away
        await pilot.pause()
        assert app.theme == "galaxy" and load_defaults().theme == "galaxy"

        app.push_screen(SettingsScreen(load_defaults()), lambda d: save_defaults(d) if d else None)
        await pilot.pause()
        await pilot.click("#create-themes")
        await pilot.pause()
        assert themes_file().exists()
        app.screen.query_one("#theme", Select).value = "sepia"  # the new file's themes are listed
        await pilot.press("ctrl+s")
        await pilot.pause()
    assert load_defaults().theme == "sepia"


def test_cli_themes(capsys):
    save_defaults(Defaults(theme="nord"))
    assert cli.main(["themes"]) == 0
    out = capsys.readouterr().out
    assert "* nord  (current)" in out and "lantern" in out and "not created yet" in out
    themes_file().write_text('[x]\nbackground = "#000"\n')
    assert cli.main(["themes"]) == 1
    assert "needs at least primary" in capsys.readouterr().err
    assert cli.main(["--theme", "nope"]) == 2


def test_postings_themes_are_built_in_and_galaxy_is_default():
    from sift.files.settings import Defaults
    from sift.tui.theme import DEFAULT_THEME, OUR_THEMES

    assert [t.name for t in OUR_THEMES] == ["galaxy", "lantern", "aurora", "midnight-ember", "neon-reef"]
    assert DEFAULT_THEME == Defaults().theme == "galaxy"
    galaxy = OUR_THEMES[0]
    assert (galaxy.primary, galaxy.background, galaxy.accent) == ("#C45AFF", "#0F0F1F", "#FF69B4")


async def test_switching_back_to_textuals_default_theme_is_saved(tmp_path):
    from sift.files.settings import Defaults, load_defaults, save_defaults
    from sift.tui.library import LibraryApp

    save_defaults(Defaults(theme="textual-dark"))  # the theme Textual starts in
    app = LibraryApp(tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        app.theme = "nord"
        await pilot.pause()
        app.theme = "textual-dark"
        await pilot.pause()
    assert load_defaults().theme == "textual-dark"


SRC = Path(__file__).resolve().parents[3] / "src" / "sift"


def test_no_hard_coded_colours_in_the_ui():
    """Rule 11: colours come from the theme (CSS variables or tui.theme.style)."""
    named = r"(?:red|green|yellow|blue|cyan|magenta|white|black|grey\d*|#[0-9a-fA-F]{3,6})"
    rx = re.compile(r"""style=["'][^"']*\b""" + named + r"""\b|["'](?:bold |italic )?""" + named + r"""["']\)""")
    assert (SRC / "tui" / "theme.py").is_file()  # a wrong path would find nothing and pass
    found = [
        f"{f.name}:{n}"
        for f in (SRC / "tui").glob("*.py")
        if f.name != "theme.py"  # the themes themselves
        for n, line in enumerate(f.read_text("utf-8").splitlines(), 1)
        if rx.search(line)
    ]
    assert found == []


async def test_renaming_books_does_not_undo_a_theme_picked_meanwhile(tmp_path):
    make_epub(tmp_path / "A.epub", ch1=CH1)
    app = LibraryApp(tmp_path)
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.pause()
        app.theme = "lantern"  # as Ctrl+P does
        await pilot.pause()
        await pilot.press("n")
        await pilot.pause()
        await pilot.press("enter")  # rename with the offered pattern
        await settle(pilot)
    assert load_defaults().theme == "lantern"


async def test_a_damaged_settings_file_is_mentioned_at_start(tmp_path):
    settings_file().parent.mkdir(parents=True, exist_ok=True)
    settings_file().write_text("{oops", "utf-8")
    app = LibraryApp(tmp_path)
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.pause()
        assert any("settings.json" in m and "can't be read" in m for m in messages(app))
