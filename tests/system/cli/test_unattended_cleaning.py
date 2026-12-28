"""Unattended cleaning from the command line: sift clean --auto, --skip and --to-reader."""

from __future__ import annotations

import json

import pytest

from samples import CH1, make_epub
from sift import cli, session
from sift.device.reader import KOBO_ENV
from sift.epub.book import EpubBook
from sift.files.settings import Defaults
from sift.session import sending
from sift.tui.app import FixerApp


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
    with pytest.raises(SystemExit) as stop:  # no book: the library, which has no --auto
        cli.main(["--auto"])
    assert stop.value.code == 2
    assert cli.main([str(tmp_path / "nope.epub"), "--auto"]) == 2
    assert "add --auto" in capsys.readouterr().err


def test_auto_can_skip_fixes(tmp_path, capsys):
    book = make_epub(tmp_path / "b.epub", ch1=CH1)
    assert cli.main([str(book), "--auto", "--no-spelling", "--skip", "repeat:the the", "--skip", "nosuch"]) == 0
    assert "--skip nosuch matched nothing" in capsys.readouterr().err
    log = json.loads((tmp_path / "changes" / "b.fixed.epub.changes.json").read_text("utf-8"))["applied"]
    assert log and not [c for c in log if c["group"] == '"the the"']


def test_auto_to_kobo_copies_and_ejects_once(tmp_path, monkeypatch, capsys):
    root = tmp_path / "KOBOeReader"
    (root / ".kobo").mkdir(parents=True)
    monkeypatch.setenv(KOBO_ENV, str(root))
    ejected = []
    monkeypatch.setattr(sending, "eject", lambda kobo: (ejected.append(kobo) or True, "ejected."))
    a, b = make_epub(tmp_path / "a.epub", ch1=CH1), make_epub(tmp_path / "b.epub", ch1=CH1)
    assert cli.main([str(a), str(b), "--auto", "--no-spelling", "--to-reader"]) == 0
    assert {p.name for p in root.glob("*.epub")} == {"a.kepub.epub", "b.kepub.epub"} and len(ejected) == 1
    out = capsys.readouterr().out
    assert "Copied a to" in out and "Copied b to" in out  # which book, every time
    assert (tmp_path / "a.fixed.epub").is_file() and not (
        tmp_path / "a.fixed.kepub.epub"
    ).exists()  # local format stays
    monkeypatch.setenv(KOBO_ENV, str(tmp_path / "gone"))
    assert cli.main([str(a), "--auto", "--no-spelling", "--to-reader"]) == 2
    assert cli.main([str(a), "--to-reader"]) == 2  # needs --auto


def test_a_failed_copy_is_an_error_and_the_kobo_is_still_ejected(tmp_path, monkeypatch, capsys):
    root = tmp_path / "KOBOeReader"
    (root / ".kobo").mkdir(parents=True)
    monkeypatch.setenv(KOBO_ENV, str(root))
    ejected = []
    monkeypatch.setattr(sending, "eject", lambda kobo: (ejected.append(kobo) or True, "ejected."))
    real = sending.send

    def flaky(path, kobo, as_kepub=True, **where):
        if path.name.startswith("b"):
            raise OSError("no space left")
        return real(path, kobo, as_kepub, **where)

    monkeypatch.setattr(sending, "send", flaky)
    a, b = make_epub(tmp_path / "a.epub", ch1=CH1), make_epub(tmp_path / "b.epub", ch1=CH1)
    assert cli.main([str(a), str(b), "--auto", "--no-spelling", "--to-reader"]) == 1
    assert "no space left" in capsys.readouterr().err and len(ejected) == 1  # a was copied, so eject it


def test_auto_says_when_it_kept_the_earlier_output(tmp_path, capsys):
    book = make_epub(tmp_path / "b.epub", ch1=CH1)
    assert cli.main([str(book), "--auto", "--no-spelling"]) == 0
    assert "Kept the earlier output" not in capsys.readouterr().out  # red herring: nothing to keep yet
    assert cli.main([str(book), "--auto", "--no-spelling"]) == 0
    assert "Kept the earlier output as b.fixed.epub.bak" in capsys.readouterr().out


def test_change_log_goes_in_a_changes_folder_and_never_blocks_the_book(tmp_path, capsys):
    book = make_epub(tmp_path / "b.epub", ch1=CH1)
    (tmp_path / "changes").write_text("a file, not a folder")  # red herring: the log can't be saved
    assert cli.main([str(book), "--auto", "--no-spelling"]) == 0
    assert (tmp_path / "b.fixed.epub").exists() and "could not save the change log" in capsys.readouterr().err
    (tmp_path / "changes").unlink()
    out = tmp_path / "out"
    assert cli.main([str(book), "--auto", "--no-spelling", "-o", f"{out}/"]) == 0
    assert (out / "changes" / "b.fixed.epub.changes.json").exists() and not list(out.glob("*.json"))


def test_a_stop_between_kobo_copies_leaves_it_connected(tmp_path, monkeypatch):
    root = tmp_path / "KOBOeReader"
    (root / ".kobo").mkdir(parents=True)
    monkeypatch.setenv(KOBO_ENV, str(root))
    ejected = []
    monkeypatch.setattr(sending, "eject", lambda kobo: (ejected.append(kobo) or True, "ejected."))
    a, b = make_epub(tmp_path / "a.epub", ch1=CH1), make_epub(tmp_path / "b.epub", ch1=CH1)
    calls = []

    def stop_second(stage, done, total):
        calls.append(stage)
        if len(calls) == 2:
            raise session.Cancelled

    reports = session.copy_then_eject([a, b], False, Defaults(), stop_second)
    assert [p.name for p in root.glob("*.epub")] == ["a.epub"] and not ejected
    assert reports[-1].level == "warning" and "not ejected" in reports[-1].text


def test_auto_can_include_an_unticked_fix(tmp_path, capsys):
    text = "<h1>Chapter 1</h1><p>It was done \u2014 at last. He waited... and waited.</p>"
    book = make_epub(tmp_path / "b.epub", ch1=text)
    assert cli.main(["clean", "--auto", "--no-spelling", str(book)]) == 0
    assert "done \u2014 at" in paragraphs(tmp_path / "b.fixed.epub")  # a style choice: left alone
    args = ["--include", "dash_style", "--include", "ellipsis", "--skip", "ellipsis", "--include", "nothing-here"]
    assert cli.main(["clean", "--auto", "--no-spelling", str(book), *args]) == 0
    got = paragraphs(tmp_path / "b.fixed.epub")
    assert "done\u2014at" in got and "waited... and" in got  # included; --skip wins over --include
    assert "--include nothing-here matched nothing" in capsys.readouterr().err
    assert cli.main(["clean", str(book), "--include", "dash_style"]) == 2  # needs --auto


def paragraphs(path):
    book = EpubBook(path)
    book.load("en")
    return " ".join(p.text for p in book.paragraphs())
