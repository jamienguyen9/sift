"""The Textual UI, driven headlessly."""

from __future__ import annotations

import pytest
from textual.widgets import Checkbox, Input

from sift.checkers.base import SPELL
from sift.clean.markup import markup_summary, repair_markup
from sift.detect.scan import group_issues
from sift.device.reader import KOBO_ENV
from sift.tui.app import FixerApp, IssueTree
from sift.tui.metadata import MetadataScreen
from sift.tui.screens import FormatScreen


@pytest.mark.asyncio
async def test_tui_toggle_ignore_edit_apply(scanned):
    book, _, issues = scanned
    sections = group_issues(issues)
    app = FixerApp(book, sections)
    async with app.run_test(size=(140, 45)) as pilot:
        await pilot.pause()
        tree = app.screen.query_one(IssueTree)
        start = set(app.selected)

        async def goto(pred):
            stack = list(tree.root.children)
            while stack:
                node = stack.pop(0)
                if node.data and pred(node.data):
                    parent = node.parent
                    while parent is not None:  # groups may sit under a collapsed check
                        parent.expand()
                        parent = parent.parent
                    await pilot.pause()  # let the tree lay out the opened lines
                    tree.move_cursor(node)
                    return node
                stack.extend(node.children)

        def uniform(r):  # a group whose fixes are all ticked or all unticked
            ids = set(app.screen.ids(r))
            return r.kind == "group" and ids and (ids <= start or not ids & start)

        await goto(uniform)
        await pilot.pause()
        await pilot.press("x")
        assert set(app.selected) != start
        await pilot.press("space")
        assert set(app.selected) == start

        # jump to the 'recieve' spelling group, edit it, then ignore zarquon

        await goto(lambda r: r.kind == "group" and r.group.key == "recieve")
        await pilot.pause()
        await pilot.press("e")
        await pilot.pause()
        inp = app.screen.query_one(Input)
        inp.value = "receive"
        await pilot.press("enter")
        await pilot.pause()
        rec = next(g for g in sections[SPELL] if g.key == "recieve")
        assert all(i.custom == "receive" and i.id in app.selected for i in rec.issues)
        await goto(lambda r: r.kind == "group" and r.group.key == "zarquon")
        await pilot.pause()
        await pilot.press("i")
        assert "zarquon" in app.new_ignores
        await pilot.press("enter")  # expand a group: lazy leaves
        await pilot.pause()
        await pilot.press("ctrl+a")
        await pilot.pause()
        assert isinstance(app.screen, FormatScreen)
        await pilot.click("#kepub")
        await pilot.pause()
    ids, fmt, repair = app.return_value[1].choice
    assert fmt == "kepub" and ids and repair is False  # no markup problems -> no checkbox, no repair


@pytest.mark.asyncio
async def test_dialog_offers_markup_repair(markup_book):
    markup = markup_summary(repair_markup(markup_book, apply=False))
    app = FixerApp(markup_book, {}, markup)  # no text fixes at all
    async with app.run_test(size=(140, 45)) as pilot:
        await pilot.press("ctrl+a")
        await pilot.pause()
        screen = app.screen
        assert isinstance(screen, FormatScreen)
        box = screen.query_one("#repair", Checkbox)
        assert box.value is True and "navigation bar" in str(screen.query_one("#markup-detail").render())
        await pilot.click("#repair")  # user can opt out
        await pilot.pause()
        assert box.value is False
        await pilot.click("#repair")
        await pilot.pause()
        await pilot.click("#epub")
        await pilot.pause()
    assert app.return_value[1].choice == (set(), "epub", True)


@pytest.mark.asyncio
async def test_tui_metadata_key(scanned):
    book, _, issues = scanned
    app = FixerApp(book, group_issues(issues))
    async with app.run_test(size=(140, 45)) as pilot:
        await pilot.press("m")
        await pilot.pause()
        assert isinstance(app.screen, MetadataScreen)
        app.screen.query_one("#f-title", Input).value = "Renamed"
        await pilot.press("ctrl+s")
        await pilot.pause()
        assert app.meta_edit is not None and app.meta_edit.title == "Renamed"
        await pilot.press("m")  # reopening shows the pending edit, not the book's old title
        await pilot.pause()
        assert app.screen.query_one("#f-title", Input).value == "Renamed"
        await pilot.press("escape")
        await pilot.pause()
        assert app.meta_edit.title == "Renamed"  # cancel keeps the earlier edit


@pytest.mark.asyncio
async def test_apply_dialog_offers_kobo(scanned, tmp_path, monkeypatch):
    book, _, issues = scanned
    root = tmp_path / "KOBOeReader"
    (root / ".kobo").mkdir(parents=True)
    monkeypatch.setenv(KOBO_ENV, str(root))
    app = FixerApp(book, group_issues(issues))
    async with app.run_test(size=(140, 45)) as pilot:
        await pilot.press("ctrl+a")
        await pilot.pause()
        assert isinstance(app.screen, FormatScreen)
        box = app.screen.query_one("#send-copy", Checkbox)
        assert box.value and "KOBOeReader" in str(box.label)
        await pilot.click("#kepub")
        await pilot.pause()
    assert app.return_value[1].choice[1] == "kepub" and app.send_copy
