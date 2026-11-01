"""Command-line flows: single file, library mode, and folder settings."""

from __future__ import annotations

import json
import tomllib
import zipfile
from pathlib import Path

import sift
from samples import CH1, make_chapters_epub, make_epub, make_meta_epub
from sift import cli, session
from sift.device.kobo import KOBO_ENV
from sift.epub.book import EpubBook
from sift.epub.metadata import read_metadata, with_changes
from sift.files.settings import Defaults, get_library, save_defaults, set_library
from sift.session import BatchRequest, ReviewResult
from sift.tui.app import FixerApp
from sift.tui.library import LibraryApp
from sift.tui.metadata import MetadataApp
from sift.tui.review import ReviewScreen
from uihelp import messages, settle


def fake_review(monkeypatch, fmt, **extra):
    """Replace the one-book app: scan for real, then 'pick' the default fixes and fmt (None = quit)."""

    def run(self):
        s = session.scan_book(self.src, self.args)
        for key, value in extra.items():
            setattr(s, key, value)
        if fmt is None:
            return (s, ReviewResult(None, set()))
        ids = {i.id for i in s.issues if i.default and i.fixable}
        return (s, ReviewResult((ids, fmt, True), ids, meta_edit=s.meta_edit, send_kobo=s.send_kobo))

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


async def test_library_clean_moves_original_to_old(tmp_path):
    lib = tmp_path / "Books"
    lib.mkdir()
    book = make_epub(lib / "Story.epub", ch1=CH1)
    original = book.read_bytes()
    notes = await clean_in_library(lib)
    assert (lib / "old" / "Story.epub").read_bytes() == original
    assert (lib / "Story.epub").read_bytes() != original  # cleaned copy in its place
    with zipfile.ZipFile(lib / "Story.epub") as zf:
        assert zf.testzip() is None
    log = json.loads((lib / "old" / "Story.epub.changes.json").read_text())
    assert log["applied"]
    assert sorted(p.name for p in lib.iterdir()) == ["Story.epub", "old"]  # no temp files left
    assert any("to Story \u00b7 EPUB. Original moved to old/." in n for n in notes)


async def test_library_kepub_and_no_changes(tmp_path):
    lib = tmp_path / "Books"
    lib.mkdir()
    make_epub(lib / "Story.epub", ch1=CH1)
    await clean_in_library(lib, None)  # user quits the review
    assert sorted(p.name for p in lib.iterdir()) == ["Story.epub"]  # untouched
    await clean_in_library(lib, "kepub")
    assert sorted(p.name for p in lib.iterdir()) == ["Story.kepub.epub", "old"]
    assert (lib / "old" / "Story.epub").exists()


async def test_library_bad_book_is_left_alone(tmp_path):
    lib = tmp_path / "Books"
    lib.mkdir()
    bad = lib / "Broken.epub"
    bad.write_text("not a zip")
    notes = await clean_in_library(lib)
    assert bad.read_text() == "not a zip" and not (lib / "old").exists()
    assert any("Could not open Broken:" in n for n in notes)


def test_dir_option_opens_library(tmp_path, monkeypatch):
    opened = []
    monkeypatch.setattr(LibraryApp, "run", lambda self: opened.append((self.folder, self.args.no_spelling)))
    assert cli.main(["--dir", str(tmp_path), "--no-spelling"]) == 0
    assert opened == [(tmp_path.resolve(), True)] and get_library() == tmp_path.resolve()


def test_forget_and_bad_dir(tmp_path, capsys):
    set_library(tmp_path)
    assert cli.main(["--forget-dir"]) == 0 and get_library() is None
    assert cli.main(["--dir", str(tmp_path / "nope")]) == 2


def test_single_file_mode_still_writes_fixed_copy(tmp_path, monkeypatch):
    book = make_epub(tmp_path / "Story.epub", ch1=CH1)
    fake_review(monkeypatch, "epub")
    assert cli.main([str(book), "--no-spelling"]) == 0
    assert (tmp_path / "Story.fixed.epub").exists() and (tmp_path / "Story.epub").exists()
    assert (tmp_path / "Story.fixed.epub.changes.json").exists()


async def test_single_file_app_scans_then_reviews(tmp_path):
    book = make_epub(tmp_path / "Story.epub", ch1=CH1)
    app = FixerApp(src=book, args=session.default_options())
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
    assert cli.main([str(src), "--set", "title=New", "--set", "authors=Ann & Bob"]) == 0
    assert src.read_bytes() == before  # the original is never changed in one-file mode
    meta = read_metadata(EpubBook(tmp_path / "Story.fixed.epub"))
    assert (meta.title, meta.authors) == ("New", ["Ann", "Bob"])
    log = json.loads((tmp_path / "Story.fixed.epub.changes.json").read_text())
    assert len(log["metadata"]) == 2
    assert "Wrote" in capsys.readouterr().out


def test_set_errors(tmp_path, capsys):
    src = make_meta_epub(tmp_path / "Story.epub")
    assert cli.main([str(src), "--set", "colour=red"]) == 1
    assert cli.main([str(src), "--set", "date=yesterday"]) == 1
    assert "Date must look like" in capsys.readouterr().err
    assert cli.main([str(src), "--set", "title=Old Title"]) == 0  # same value: nothing written
    assert not (tmp_path / "Story.fixed.epub").exists()
    assert cli.main(["--meta"]) == 2  # needs a book


def test_meta_form(tmp_path, monkeypatch):
    src = make_meta_epub(tmp_path / "Story.epub")
    monkeypatch.setattr(MetadataApp, "run", lambda self: with_changes(self.meta, {"series": "Epic"}))
    assert cli.main([str(src), "--meta"]) == 0
    assert read_metadata(EpubBook(tmp_path / "Story.fixed.epub")).series == "Epic"
    monkeypatch.setattr(MetadataApp, "run", lambda self: None)  # cancelled
    (tmp_path / "Story.fixed.epub").unlink()
    assert cli.main([str(src), "--meta"]) == 0
    assert not (tmp_path / "Story.fixed.epub").exists()


def test_review_metadata_is_saved_with_fixes(tmp_path, monkeypatch):
    src = make_epub(tmp_path / "Story.epub", ch1=CH1)

    def review(self):
        s = session.scan_book(self.src, self.args)
        meta = with_changes(read_metadata(s.book), {"title": "Renamed"})
        return (s, ReviewResult((set(), "epub", False), set(), meta_edit=meta))  # only metadata

    monkeypatch.setattr(FixerApp, "run", review)
    assert cli.main([str(src), "--no-spelling"]) == 0
    assert read_metadata(EpubBook(tmp_path / "Story.fixed.epub")).title == "Renamed"
    log = json.loads((tmp_path / "Story.fixed.epub.changes.json").read_text())
    assert log["metadata"] == ["title: T → Renamed"]


# Volumes and Kobo


def test_chapters_and_split(tmp_path, capsys):
    src = make_chapters_epub(tmp_path / "Long Road.epub", n=12)
    before = src.read_bytes()
    assert cli.main([str(src), "--chapters"]) == 0
    out = capsys.readouterr().out
    assert "12 chapters (numbers from the chapter titles)" in out and "     3  Chapter 3: Part 3" in out
    assert cli.main([str(src), "--split", "1-6: Rise, 7-", "--split-title", "{title} Book {n}"]) == 0
    assert src.read_bytes() == before  # one-file mode never changes the book
    assert read_metadata(EpubBook(tmp_path / "Long Road Vol. 1.epub")).title == "Long Road Book 1: Rise"
    assert cli.main([str(src), "--split", "every 6"]) == 0  # second run: new names, nothing overwritten
    assert (tmp_path / "Long Road Vol. 1 (2).epub").exists()
    assert cli.main([str(src), "--split", "1-99"]) == 1
    assert "last chapter is 12" in capsys.readouterr().err
    assert cli.main(["--split", "every 5"]) == 2


def test_review_sends_to_kobo(tmp_path, monkeypatch, capsys):
    src = make_epub(tmp_path / "Story.epub", ch1=CH1)
    root = tmp_path / "KOBOeReader"
    (root / ".kobo").mkdir(parents=True)
    monkeypatch.setenv(KOBO_ENV, str(root))
    monkeypatch.setattr(session, "eject", lambda k: (True, "KOBOeReader ejected. You can unplug it."))

    def review(self):
        s = session.scan_book(self.src, self.args)
        return (s, ReviewResult((set(), "epub", False), set(), send_kobo=True))

    monkeypatch.setattr(FixerApp, "run", review)
    assert cli.main([str(src), "--no-spelling"]) == 0
    assert (root / "Story.epub").read_bytes() == (tmp_path / "Story.fixed.epub").read_bytes()  # no ".fixed"
    assert "Copied to KOBOeReader" in capsys.readouterr().out
    (root / ".kobo").rmdir()  # unplugged: the book is still written, with a note
    assert cli.main([str(src), "--no-spelling"]) == 0
    assert "No Kobo found" in capsys.readouterr().out


# Unattended cleaning, batches and renaming


def test_auto_several_files(tmp_path, capsys):
    books = [make_epub(tmp_path / f"{n}.epub", ch1=CH1) for n in ("One", "Two")]
    monkey_review = FixerApp.run
    FixerApp.run = lambda self: (_ for _ in ()).throw(AssertionError("no review in --auto"))
    try:
        assert cli.main([*map(str, books), "--auto", "--format", "kepub", "--no-spelling"]) == 0
    finally:
        FixerApp.run = monkey_review
    assert (tmp_path / "One.fixed.kepub.epub").exists() and (tmp_path / "Two.fixed.kepub.epub").exists()
    assert cli.main([str(books[0]), str(books[1])]) == 2  # several files need --auto
    assert cli.main(["--auto"]) == 2
    assert cli.main([str(tmp_path / "nope.epub"), "--auto"]) == 2
    assert "add --auto" in capsys.readouterr().err


def test_batch_from_library(tmp_path):
    lib = tmp_path / "Books"
    lib.mkdir()
    good = make_epub(lib / "Story.epub", ch1=CH1)
    bad = lib / "Broken.epub"
    bad.write_text("not a zip")
    save_defaults(Defaults(rename_pattern="{title}[ by {author}]"))
    req = BatchRequest([good, bad], "epub", True, False, True)
    seen = []
    message, lines = session.run_batch(req, session.default_options(), lambda *p: seen.append(p))
    assert message == "Batch done: 1 cleaned, 1 failed."
    assert lines[0].startswith("OK      Story \u00b7 EPUB") and lines[1].endswith("renamed to T")  # no author: left out
    assert lines[2].startswith("FAILED  Broken:")
    assert sorted(p.name for p in lib.iterdir()) == ["Broken.epub", "T.epub", "old"]
    assert sorted(p.name for p in (lib / "old").iterdir()) == ["T.epub", "T.epub.changes.json"]
    assert any(stage.startswith("Book 1 of 2: Story\n") for stage, *_ in seen)  # progress per book


def test_batch_reports_the_older_copy_it_moved(tmp_path):
    lib = tmp_path / "Books"
    lib.mkdir()
    story = make_epub(lib / "Story.epub", ch1=CH1)
    (lib / "Story.kepub.epub").write_bytes(b"older kepub")
    req = BatchRequest([story], "kepub", False, False, False)
    _, lines = session.run_batch(req, session.default_options())
    assert any("the older Story \u00b7 KEPUB was moved to old/" in line for line in lines), lines
    assert (lib / "old" / "Story.kepub.epub").read_bytes() == b"older kepub"


async def test_rename_after_cleaning_in_library(tmp_path):
    lib = tmp_path / "Books"
    lib.mkdir()
    make_epub(lib / "story-scraped.epub", ch1=CH1)
    save_defaults(Defaults(rename_pattern="{author} - {title}", rename_after_clean=True))
    notes = await clean_in_library(lib)
    assert sorted(p.name for p in lib.iterdir()) == ["T.epub", "old"]
    assert any(n.endswith(" Renamed to T.") for n in notes)


def test_clear_cache(capsys):
    assert cli.main(["--clear-cache"]) == 0
    assert "Deleted 0 saved scan(s)." in capsys.readouterr().out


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
    assert cli.main([str(src), "--split", " "]) == 2 and "--split needs ranges" in capsys.readouterr().err
    assert cli.main([str(src), "--auto", "--rules", str(tmp_path / "none.toml")]) == 2
    with pytest.raises(SystemExit):
        cli.main([str(src), "--report-only", "--spell-freq-ignore", "-1"])
    with pytest.raises(EpubError, match="overwrite"):
        output_path(src, str(src), "epub")


def test_long_names_stay_under_the_file_system_limit(tmp_path):
    from sift.epub.split import volume_names
    from sift.files.library import final_name, fit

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
    assert out.split() == ["False", "False"]  # --help and --report-only stay quick


def test_version_matches_pyproject():
    project = tomllib.loads((Path(__file__).parents[2] / "pyproject.toml").read_text())["project"]
    assert project["name"] == "sift" and project["version"] == sift.__version__


def test_auto_can_skip_fixes(tmp_path, capsys):
    book = make_epub(tmp_path / "b.epub", ch1=CH1)
    assert cli.main([str(book), "--auto", "--no-spelling", "--skip", "repeat:the the", "--skip", "nosuch"]) == 0
    assert "--skip nosuch matched nothing" in capsys.readouterr().err
    log = json.loads((tmp_path / "b.fixed.epub.changes.json").read_text("utf-8"))["applied"]
    assert log and not [c for c in log if c["group"] == '"the the"']


def test_report_context_shows_names_and_sentences(tmp_path, capsys):
    book = make_epub(tmp_path / "b.epub", ch1=CH1)
    assert cli.main([str(book), "--report-only", "--no-spelling", "--context"]) == 0
    out = capsys.readouterr().out
    assert "(repeat) Repeated word" in out and "[ the → ]" in out
    assert cli.main([str(book), "--no-spelling", "--context"]) == 2  # needs --report-only


def test_auto_to_kobo_copies_and_ejects_once(tmp_path, monkeypatch, capsys):
    root = tmp_path / "KOBOeReader"
    (root / ".kobo").mkdir(parents=True)
    monkeypatch.setenv(KOBO_ENV, str(root))
    ejected = []
    monkeypatch.setattr(session, "eject", lambda kobo: (ejected.append(kobo) or True, "ejected."))
    a, b = make_epub(tmp_path / "a.epub", ch1=CH1), make_epub(tmp_path / "b.epub", ch1=CH1)
    assert cli.main([str(a), str(b), "--auto", "--no-spelling", "--to-kobo"]) == 0
    assert {p.name for p in root.glob("*.epub")} == {"a.kepub.epub", "b.kepub.epub"} and len(ejected) == 1
    monkeypatch.setenv(KOBO_ENV, str(tmp_path / "gone"))
    assert cli.main([str(a), "--auto", "--no-spelling", "--to-kobo"]) == 2
    assert cli.main([str(a), "--to-kobo"]) == 2  # needs --auto
