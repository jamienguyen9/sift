"""Slow library work runs behind a progress screen, and a copy can be stopped between books."""

from __future__ import annotations

import importlib
import threading

import pytest
from textual.widgets import Label

from samples import CH1, make_chapters_epub, make_epub, make_part_epub
from sift.device.reader import KOBO_ENV
from sift.tui.downloads import DownloadsScreen
from sift.tui.join import JoinScreen
from sift.tui.library import LibraryApp
from sift.tui.paths import PathScreen
from sift.tui.progress import WorkScreen
from sift.tui.split import SplitScreen
from uihelp import messages, settle, until


class Held:
    """A function that waits to be released, so a test can look at the app while it runs."""

    def __init__(self, monkeypatch, target):
        module, name = target.rsplit(".", 1)
        real = getattr(importlib.import_module(module), name)
        self.started, self.release = threading.Event(), threading.Event()

        def slow(*args, **kwargs):
            self.started.set()
            assert self.release.wait(30), "the app was blocked while this ran"
            return real(*args, **kwargs)

        monkeypatch.setattr(target, slow)


def stage(app):
    return str(app.screen.query_one("#work-stage", Label).render())


@pytest.mark.parametrize(
    "target, keys, dialog",
    [
        ("sift.tui.library.read_contents", ("v",), SplitScreen),
        ("sift.tui.library.plan_join", ("a", "j"), JoinScreen),
        ("sift.tui.library.find_downloads", ("i",), DownloadsScreen),
    ],
)
async def test_reading_books_for_a_dialog_does_not_freeze_the_library(tmp_path, monkeypatch, target, keys, dialog):
    lib, downloads = tmp_path / "Books", tmp_path / "Downloads"
    lib.mkdir()
    downloads.mkdir()
    make_chapters_epub(lib / "Long Road.epub", n=6)
    if keys[-1] == "j":
        make_part_epub(lib / "Long Road.epub", 1, 3)
        make_part_epub(lib / "Long Road 2.epub", 4, 6)
    make_epub(downloads / "new.epub", ch1=CH1)
    monkeypatch.setattr("sift.tui.library.downloads_folder", lambda d: downloads)
    held = Held(monkeypatch, target)
    app = LibraryApp(lib)
    async with app.run_test(size=(150, 40)) as pilot:
        await pilot.pause()
        await pilot.press(*keys)
        await until(pilot, held.started.is_set)
        assert isinstance(app.screen, WorkScreen)
        held.release.set()
        await settle(pilot)
        assert isinstance(app.screen, dialog), messages(app)


async def test_split_shows_which_volume_it_is_writing(tmp_path, monkeypatch):
    make_chapters_epub(tmp_path / "Long Road.epub", n=12)
    held = Held(monkeypatch, "sift.epub.split.build_volume")
    app = LibraryApp(tmp_path)
    async with app.run_test(size=(150, 40)) as pilot:
        await pilot.pause()
        await pilot.press("v")
        await settle(pilot)
        app.screen.query_one("#ranges").text = "1-6\n7-12"
        await pilot.pause()
        await pilot.press("ctrl+s")
        await until(pilot, held.started.is_set)
        assert isinstance(app.screen, WorkScreen)
        await until(pilot, lambda: "volume 1 of 2" in stage(app))
        held.release.set()
        await settle(pilot)
        assert any("Made 2 volumes" in m for m in messages(app))


async def test_a_copy_can_be_stopped_between_books_and_is_not_ejected(tmp_path, monkeypatch):
    lib, root = tmp_path / "Books", tmp_path / "KOBOeReader"
    lib.mkdir()
    for name in ("a", "b", "c"):
        make_epub(lib / f"{name}.epub", ch1=CH1)
    (root / ".kobo").mkdir(parents=True)
    monkeypatch.setenv(KOBO_ENV, str(root))
    ejected = []
    monkeypatch.setattr("sift.session.sending.eject", lambda k: ejected.append(k) or (True, "ejected"))
    held = Held(monkeypatch, "sift.session.sending.send")
    app = LibraryApp(lib)
    async with app.run_test(size=(150, 30)) as pilot:
        await pilot.pause()
        await pilot.press("a", "k")
        await pilot.pause()
        await pilot.click("#epub")
        await until(pilot, held.started.is_set)
        assert isinstance(app.screen, WorkScreen)
        await pilot.press("escape")
        held.release.set()
        await settle(pilot)
        [note] = [m for m in messages(app) if m.startswith("Copied to")]
        assert "Stopped before copying the rest" in note and "not ejected" in note
    assert [p.name for p in root.glob("*.epub")] == ["a.epub"] and ejected == []


async def test_no_library_key_acts_while_another_screen_is_open(tmp_path):
    app = LibraryApp(tmp_path)
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.pause()
        app.push_screen(PathScreen())
        await pilot.pause()
        for binding in LibraryApp.BINDINGS:
            assert app.check_action(binding.action, ()) is False, binding.action
