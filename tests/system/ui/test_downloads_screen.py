"""i in the library: the downloads dialog, then the books cleaned into the library."""

from __future__ import annotations

from pathlib import Path

from textual.widgets import DataTable, Label

from samples import make_toc_epub
from sift.files.library import OLD_DIR
from sift.files.settings import Defaults, save_defaults
from sift.session import BatchRequest, ScanOptions, run_batch
from sift.tui.downloads import DownloadsScreen
from sift.tui.library import LibraryApp
from sift.tui.widgets import Checkbox
from uihelp import messages

CH1 = "<h1>Chapter 1</h1><p>He waited... and waited.</p>"
CH2 = "<h1>Chapter 2</h1><p>Dawn came... at last.</p>"
JANE = {"title": "Long Road", "author": "Jane Doe"}


def folders(tmp_path):
    lib, dl = tmp_path / "Books", tmp_path / "Downloads"
    lib.mkdir()
    dl.mkdir()
    save_defaults(Defaults(downloads_folder=str(dl)))
    return lib, dl


async def test_i_brings_in_downloads(tmp_path):
    lib, dl = folders(tmp_path)
    book = make_toc_epub(lib / "Long Road.epub", [CH1], **JANE)
    run_batch(BatchRequest([book], "epub", False, False, False), ScanOptions(no_spelling=True))
    update = make_toc_epub(dl / "long-road-new.epub", [CH1, CH2], **JANE)
    other = make_toc_epub(dl / "other.epub", [CH2], title="Other", author="Jo")
    (dl / "junk.epub").write_bytes(b"not yet")
    app = LibraryApp(lib, options=ScanOptions(no_spelling=True))
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        await pilot.press("i")
        await pilot.pause()
        screen = app.screen
        assert isinstance(screen, DownloadsScreen)
        boxes = list(screen.query(Checkbox).filter(".download"))
        assert len(boxes) == 2  # the junk file can't be ticked
        notes = [str(lb.render()) for lb in screen.query(".row-note")]
        assert "replaces Long Road" in notes[0] and "new book" in notes[1]
        assert any("still downloading" in str(lb.render()) for lb in screen.query(Label))
        boxes[1].value = False  # leave the new book for later
        await pilot.click("#epub")
        await app.workers.wait_for_complete()
        await pilot.pause()
        await pilot.press("escape")  # the report
        await pilot.pause()
        assert [Path(k.value).name for k in app.query_one(DataTable).rows] == ["Long Road.epub"]
        await pilot.press("q")
    assert not update.exists() and (lib / OLD_DIR / "long-road-new.epub").is_file()
    assert other.is_file() and (dl / "junk.epub").is_file()


async def test_i_with_an_empty_downloads_folder_says_so(tmp_path):
    lib, dl = folders(tmp_path)
    app = LibraryApp(lib)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        await pilot.press("i")
        await pilot.pause()
        assert not isinstance(app.screen, DownloadsScreen)
        assert any(m.startswith("No EPUBs in") for m in messages(app))
        await pilot.press("q")
