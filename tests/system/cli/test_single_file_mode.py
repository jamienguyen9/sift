"""One book from the command line: review, metadata, splitting, output names, and the command itself."""

from __future__ import annotations

import json
import tomllib
from pathlib import Path

import pytest

import sift
from samples import CH1, make_chapters_epub, make_epub, make_meta_epub
from sift import cli, session
from sift.device.reader import KOBO_ENV
from sift.epub.book import EpubBook
from sift.epub.metadata import read_metadata, with_changes
from sift.session import ReviewResult, sending
from sift.tui.app import FixerApp
from sift.tui.library import LibraryApp
from sift.tui.metadata import MetadataApp
from sift.tui.review import ReviewScreen
from uihelp import messages, settle


def fake_review(monkeypatch, fmt, **extra):
    """Replace the one-book app: scan for real, then 'pick' the default fixes and fmt (None = quit)."""

    def run(self):
        s = session.scan_book(self.src, self.options)
        for key, value in extra.items():
            setattr(s, key, value)
        if fmt is None:
            return (s, ReviewResult(None, set()))
        ids = {i.id for i in s.issues if i.default and i.fixable}
        return (s, ReviewResult((ids, fmt, True), ids, meta_edit=s.meta_edit, send_copy=s.send_copy))

    monkeypatch.setattr(FixerApp, "run", run)


async def clean_in_library(lib, fmt="epub"):
    """Open the first book in the library app, apply the default fixes as fmt (None = quit)."""
    app = LibraryApp(lib)
    async with app.run_test(size=(120, 36)) as pilot:
        await pilot.pause()
        await pilot.press("enter")
        await settle(pilot)
        if isinstance(app.screen, ReviewScreen):
            if fmt is None:
                await pilot.press("q")
            else:
                await pilot.press("ctrl+a")
                await pilot.pause()
                await pilot.click(f"#{fmt}")
            await settle(pilot)
        assert app.screen is app.screen_stack[0]
        return messages(app)


def test_single_file_mode_still_writes_fixed_copy(tmp_path, monkeypatch):
    book = make_epub(tmp_path / "Story.epub", ch1=CH1)
    fake_review(monkeypatch, "epub")
    assert cli.main([str(book), "--no-spelling"]) == 0
    assert (tmp_path / "Story.fixed.epub").exists() and (tmp_path / "Story.epub").exists()
    assert (tmp_path / "changes" / "Story.fixed.epub.changes.json").exists()
    assert not list(tmp_path.glob("*.json"))  # the log stays out of the books' folder


async def test_single_file_app_scans_then_reviews(tmp_path):
    book = make_epub(tmp_path / "Story.epub", ch1=CH1)
    app = FixerApp(src=book, options=session.ScanOptions())
    async with app.run_test(size=(120, 36)) as pilot:
        await settle(pilot)
        assert isinstance(app.screen, ReviewScreen)
        await pilot.press("q")
        await pilot.pause()
    s, r = app.return_value
    assert s.issues and r.choice is None


# Metadata


def test_set_writes_fixed_copy(tmp_path, capsys):
    src = make_meta_epub(tmp_path / "Story.epub")
    before = src.read_bytes()
    assert cli.main(["meta", str(src), "--set", "title=New", "--set", "authors=Ann & Bob"]) == 0
    assert src.read_bytes() == before  # the original is never changed in one-file mode
    meta = read_metadata(EpubBook(tmp_path / "Story.fixed.epub"))
    assert (meta.title, meta.authors) == ("New", ["Ann", "Bob"])
    log = json.loads((tmp_path / "changes" / "Story.fixed.epub.changes.json").read_text())
    assert len(log["metadata"]) == 2
    assert "Wrote" in capsys.readouterr().out


def test_set_errors(tmp_path, capsys):
    src = make_meta_epub(tmp_path / "Story.epub")
    assert cli.main(["meta", str(src), "--set", "colour=red"]) == 1
    assert cli.main(["meta", str(src), "--set", "date=yesterday"]) == 1
    assert "Date must look like" in capsys.readouterr().err
    assert cli.main(["meta", str(src), "--set", "title=Old Title"]) == 0  # same value: nothing written
    assert not (tmp_path / "Story.fixed.epub").exists()
    with pytest.raises(SystemExit) as stop:  # needs a book
        cli.main(["meta"])
    assert stop.value.code == 2


def test_meta_form(tmp_path, monkeypatch):
    src = make_meta_epub(tmp_path / "Story.epub")
    monkeypatch.setattr(MetadataApp, "run", lambda self: with_changes(self.meta, {"series": "Epic"}))
    assert cli.main(["meta", str(src)]) == 0
    assert read_metadata(EpubBook(tmp_path / "Story.fixed.epub")).series == "Epic"
    monkeypatch.setattr(MetadataApp, "run", lambda self: None)  # cancelled
    (tmp_path / "Story.fixed.epub").unlink()
    assert cli.main(["meta", str(src)]) == 0
    assert not (tmp_path / "Story.fixed.epub").exists()


def test_review_metadata_is_saved_with_fixes(tmp_path, monkeypatch):
    src = make_epub(tmp_path / "Story.epub", ch1=CH1)

    def review(self):
        s = session.scan_book(self.src, self.options)
        meta = with_changes(read_metadata(s.book), {"title": "Renamed"})
        return (s, ReviewResult((set(), "epub", False), set(), meta_edit=meta))  # only metadata

    monkeypatch.setattr(FixerApp, "run", review)
    assert cli.main([str(src), "--no-spelling"]) == 0
    assert read_metadata(EpubBook(tmp_path / "Story.fixed.epub")).title == "Renamed"
    log = json.loads((tmp_path / "changes" / "Story.fixed.epub.changes.json").read_text())
    assert log["metadata"] == ["title: T → Renamed"]


# Volumes and Kobo


def test_chapters_and_split(tmp_path, capsys):
    src = make_chapters_epub(tmp_path / "Long Road.epub", n=12)
    before = src.read_bytes()
    assert cli.main(["chapters", str(src)]) == 0
    out = capsys.readouterr().out
    assert "12 chapters (numbers from the chapter titles)" in out and "     3  Chapter 3: Part 3" in out
    assert cli.main(["split", str(src), "1-6: Rise, 7-", "--title", "{title} Book {n}"]) == 0
    assert src.read_bytes() == before  # one-file mode never changes the book
    assert read_metadata(EpubBook(tmp_path / "Long Road Vol. 1.epub")).title == "Long Road Book 1: Rise"
    assert cli.main(["split", str(src), "every 6"]) == 0  # second run: new names, nothing overwritten
    assert (tmp_path / "Long Road Vol. 1 (2).epub").exists()
    assert cli.main(["split", str(src), "1-99"]) == 1
    assert "last chapter is 12" in capsys.readouterr().err
    with pytest.raises(SystemExit) as stop:  # no book: "every 5" is taken as one, RANGES is missing
        cli.main(["split", "every 5"])
    assert stop.value.code == 2


def test_review_sends_to_kobo(tmp_path, monkeypatch, capsys):
    src = make_epub(tmp_path / "Story.epub", ch1=CH1)
    root = tmp_path / "KOBOeReader"
    (root / ".kobo").mkdir(parents=True)
    monkeypatch.setenv(KOBO_ENV, str(root))
    monkeypatch.setattr(sending, "eject", lambda k: (True, "KOBOeReader ejected. You can unplug it."))

    def review(self):
        s = session.scan_book(self.src, self.options)
        return (s, ReviewResult((set(), "epub", False), set(), send_copy=True))

    monkeypatch.setattr(FixerApp, "run", review)
    from sift.files.settings import Defaults, save_defaults

    save_defaults(Defaults(kobo_as_kepub=False))  # the copy keeps the saved file's format
    assert cli.main([str(src), "--no-spelling"]) == 0
    assert (root / "Story.epub").read_bytes() == (tmp_path / "Story.fixed.epub").read_bytes()  # no ".fixed"
    assert "to KOBOeReader" in capsys.readouterr().out
    (root / ".kobo").rmdir()  # unplugged: the book is still written, with a note
    assert cli.main([str(src), "--no-spelling"]) == 0
    assert "No e-reader found" in capsys.readouterr().err  # nothing was copied: an error


# Unattended cleaning, batches and renaming


def test_clear_cache(capsys):
    assert cli.main(["cache", "clear"]) == 0
    assert "Deleted 0 saved scans." in capsys.readouterr().out


def test_output_options_and_formats(tmp_path, capsys):
    import pytest

    from sift.common.errors import EpubError
    from sift.epub.writer import output_path

    src = make_epub(tmp_path / "b.epub", ch1=CH1)
    assert cli.main([str(src), "--auto", "-o", str(tmp_path / "new") + "/"]) == 0  # a folder, made for you
    assert (tmp_path / "new" / "b.fixed.epub").is_file()
    kepub = make_epub(tmp_path / "k.kepub.epub", ch1=CH1)
    assert cli.main([str(kepub), "--auto"]) == 0  # no --format: keeps the source's format
    assert (tmp_path / "k.fixed.kepub.epub").is_file()
    assert cli.main(["split", str(src), " "]) == 2 and "sift split needs ranges" in capsys.readouterr().err
    assert cli.main([str(src), "--auto", "--rules", str(tmp_path / "none.toml")]) == 2
    with pytest.raises(SystemExit):
        cli.main(["report", str(src), "--spell-freq-ignore", "-1"])
    with pytest.raises(EpubError, match="overwrite"):
        output_path(src, str(src), "epub")


def test_long_names_stay_under_the_file_system_limit(tmp_path):
    from sift.common.filenames import fit
    from sift.epub.split import volume_names
    from sift.files.library import final_name

    stem = "斗破苍穹" * 30  # 360 bytes
    for name in (
        fit(stem, ".fixed.epub"),
        final_name(tmp_path / f"{stem}.epub", "kepub"),
        *volume_names(tmp_path / f"{stem}.epub", 12),
    ):
        assert len(name.encode()) <= 235 and name.startswith("斗破")
    src = make_epub(tmp_path / ("A" * 240 + ".epub"), ch1=CH1)
    assert cli.main([str(src), "--auto"]) == 0  # the output and its temp file used to be too long


def test_command_line_starts_without_loading_the_ui():
    import subprocess
    import sys

    code = "import sys, sift.cli; print('textual' in sys.modules, 'fontTools' in sys.modules)"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout
    assert out.split() == ["False", "False"]  # --help and sift report stay quick


def test_version_matches_pyproject():
    project = tomllib.loads((Path(__file__).parents[3] / "pyproject.toml").read_text())["project"]
    assert project["name"] == "sift"
    assert project["version"] == sift.__version__, "reinstall (uv sync) after changing the version"


def test_version_option(capsys):
    with pytest.raises(SystemExit) as stop:
        cli.main(["--version"])
    assert stop.value.code == 0
    assert capsys.readouterr().out == f"sift {sift.__version__}\n"


def test_report_context_shows_names_and_sentences(tmp_path, capsys):
    book = make_epub(tmp_path / "b.epub", ch1=CH1)
    assert cli.main(["report", str(book), "--no-spelling", "--context"]) == 0
    out = capsys.readouterr().out
    assert "(repeat) Repeated word" in out and "[ the → ]" in out
    assert cli.main(["report", "--context", str(book), "--no-spelling"]) == 0  # the book is not its value
    capsys.readouterr()
    assert cli.main(["report", str(book), "--no-spelling", "--context", "--examples", "0"]) == 0
    out = capsys.readouterr().out
    assert "(repeat) Repeated word" in out and "[ the → ]" not in out
    with pytest.raises(SystemExit) as stop:  # --context belongs to sift report
        cli.main([str(book), "--no-spelling", "--context"])
    assert stop.value.code == 2 and "--context is now: sift report BOOK --context" in capsys.readouterr().err
    assert cli.main(["report", str(book), "--examples", "1"]) == 2  # needs --context
