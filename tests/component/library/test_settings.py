"""Saved defaults: what is stored, and how bad or unwritable settings are handled."""

from __future__ import annotations

import json

from textual.app import App

from sift.common.textutil import plural
from sift.files.settings import (
    Defaults,
    load_defaults,
    load_settings,
    save_defaults,
    set_setting,
    settings_file,
    settings_problem,
    update_defaults,
)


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


def test_counts_read_as_words():
    assert plural(1, "fix", "fixes") == "1 fix" and plural(12, "fix", "fixes") == "12 fixes"
    assert plural(0, "book") == "0 books" and plural(1_234, "book") == "1,234 books"


def test_downloads_folder_defaults_to_home_downloads(tmp_path):
    from pathlib import Path

    from sift import session

    assert session.downloads_folder(Defaults()) == Path.home() / "Downloads"
    assert session.downloads_folder(Defaults(downloads_folder=str(tmp_path))) == tmp_path


def test_downloads_folder_stays_out_of_the_library(tmp_path):
    import pytest

    from sift.files.settings import set_library
    from sift.tui.settings import check_downloads_folder

    lib = tmp_path / "Books"
    (lib / "in").mkdir(parents=True)
    set_library(lib)
    assert check_downloads_folder("") == ""
    assert check_downloads_folder(str(tmp_path)) == str(tmp_path)  # the library inside it is fine
    for bad in (lib, lib / "in", tmp_path / "missing"):
        with pytest.raises(ValueError):
            check_downloads_folder(str(bad))


def test_a_damaged_settings_file_is_reported_and_never_overwritten():
    typo = '{"library": "/books",}'
    settings_file().parent.mkdir(parents=True, exist_ok=True)
    settings_file().write_text(typo, "utf-8")
    problem = settings_problem()
    assert str(settings_file()) in problem and "settings.json.bad" in problem
    assert set_setting("library_sort", "author") is None
    assert settings_file().with_name("settings.json.bad").read_text("utf-8") == typo
    assert load_settings() == {"library_sort": "author"} and not settings_problem()
    settings_file().write_text("[1]")  # valid JSON but not settings: kept too, beside the first
    set_setting("library_sort", "title")
    assert settings_file().with_name("settings.json.2.bad").read_text() == "[1]"


def test_updating_one_default_keeps_the_others():
    save_defaults(Defaults(theme="lantern"))
    assert update_defaults(rename_pattern="{title}") is None
    d = load_defaults()
    assert (d.theme, d.rename_pattern) == ("lantern", "{title}")
