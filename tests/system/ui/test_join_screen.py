"""Joining marked books in the library: the dialog, the joined book in the folder, the parts in old/."""

from __future__ import annotations

from pathlib import Path

from textual.widgets import DataTable, Input

from samples import make_part_epub
from sift.epub.join import plan_join
from sift.files.library import file_stamp
from sift.session import join_in_library
from sift.tui.join import JoinScreen
from sift.tui.library import MARK, LibraryApp


async def test_library_joins_the_marked_books(tmp_path):
    lib = tmp_path / "Books"
    lib.mkdir()
    a = make_part_epub(lib / "Long Road 2.epub", 4, 8, title="Long Road 2")
    b = make_part_epub(lib / "Long Road 1.epub", 1, 5, title="Long Road 1")
    originals = {p.name: p.read_bytes() for p in (a, b)}
    app = LibraryApp(lib)
    async with app.run_test(size=(150, 40)) as pilot:
        await pilot.pause()
        await pilot.press("j")  # nothing marked: nothing opens
        await pilot.pause()
        assert not isinstance(app.screen, JoinScreen)
        await pilot.press("a", "j")
        await pilot.pause()
        screen = app.screen
        assert isinstance(screen, JoinScreen)
        rows = screen.query_one(DataTable)
        assert rows.row_count == 2
        assert "Long Road 1" in str(rows.get_row_at(0)[0])  # in chapter order, not list order
        title = screen.query_one("#join-title", Input)
        assert title.value == "Long Road 1"
        title.value = "Long Road"
        await pilot.press("ctrl+s")
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert [Path(k.value).name for k in app.query_one(DataTable).rows] == ["Long Road.epub"]
        await pilot.press("q")
    assert {p.name: p.read_bytes() for p in (lib / "old").iterdir()} == originals


def test_join_in_library_refuses_a_part_changed_meanwhile(tmp_path):
    a = make_part_epub(tmp_path / "a.epub", 1, 3)
    b = make_part_epub(tmp_path / "b.epub", 4, 6)
    stamps = [file_stamp(a), file_stamp(b)]
    plan = plan_join([a, b])
    b.write_bytes(b.read_bytes() + b"\0")  # another program saved it
    report = join_in_library(plan, "Long Road", stamps)
    assert report.failed and "changed" in report.text
    assert sorted(p.name for p in tmp_path.glob("*.epub")) == ["a.epub", "b.epub"] and not (tmp_path / "old").exists()


async def test_a_failed_join_keeps_the_marks_it_shows(tmp_path):
    lib = tmp_path / "Books"
    lib.mkdir()
    a = make_part_epub(lib / "Long Road 1.epub", 1, 3)
    b = make_part_epub(lib / "Long Road 2.epub", 4, 6)
    app = LibraryApp(lib)
    async with app.run_test(size=(150, 40)) as pilot:
        await pilot.pause()
        await pilot.press("a", "j")
        await pilot.pause()
        assert isinstance(app.screen, JoinScreen)
        b.write_bytes(b.read_bytes() + b"\0")  # another program saved a part meanwhile: the join is refused
        await pilot.press("ctrl+s")
        await app.workers.wait_for_complete()
        await pilot.pause()
        table = app.query_one(DataTable)
        shown = {Path(k.value) for k in table.rows if table.get_row(k)[0] == MARK}
        assert shown == app.marked == {a, b}  # still marked, as the list shows, ready to try again
        await pilot.press("q")
    assert not (lib / "old").exists()
