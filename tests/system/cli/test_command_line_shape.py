"""The command line's shape: one command per kind of run, the sift BOOK shortcut, hints for removed flags."""

from __future__ import annotations

import pytest

from sift.cliargs import parse


@pytest.mark.parametrize(
    "argv, command",
    [
        ([], "library"),
        (["--theme", "galaxy"], "library"),
        (["--no-spelling"], "library"),
        (["book.epub"], "clean"),
        (["Book.EPUB"], "clean"),
        (["/home/me/My Book.epub"], "clean"),
        (["split.epub"], "clean"),  # a book named like a command is still a book
        (["--no-spelling", "book.epub"], "clean"),
        (["--auto", "a.epub", "b.epub"], "clean"),
        (["split", "book.epub", "every 500"], "split"),
        (["report", "book.epub"], "report"),
    ],
)
def test_with_command_picks_the_command(argv, command):
    assert parse(argv).command == command


def test_namespaces_keep_the_names_cli_reads():
    a = parse(["split", "b.epub", "1-5", "--title", "{title} {n}"])
    assert (a.book, a.split, a.split_title) == ("b.epub", "1-5", "{title} {n}")
    a = parse(["join", "a.epub", "b.epub", "--title", "Road"])
    assert (a.epub, a.join_title) == (["a.epub", "b.epub"], "Road")
    a = parse(["fonts", "--list"])
    assert a.kobo_fonts and a.fonts == []
    a = parse(["library", "--forget"])
    assert a.forget_dir and a.dir is None
    assert parse(["cache", "clear"]).action == "clear"


@pytest.mark.parametrize(
    "argv, hint",
    [
        (["book.epub", "--split", "1-5"], "--split is now: sift split BOOK RANGES"),
        (["--split=1-5", "book.epub"], "--split is now: sift split BOOK RANGES"),
        (["book.epub", "--report-only"], "--report-only is now: sift report BOOK"),
        (["--themes"], "--themes is now: sift themes"),
        (["--dir", "~/Books"], "--dir is now: sift library DIR"),
        (["--join", "a.epub", "b.epub"], "--join is now: sift join BOOK BOOK..."),
        (["a.epub", "--auto", "--to-kobo"], "--to-kobo is now: --to-reader"),
    ],
)
def test_removed_flags_name_their_replacement(argv, hint, capsys):
    with pytest.raises(SystemExit) as stop:
        parse(argv)
    assert stop.value.code == 2 and capsys.readouterr().err.strip().endswith(hint)


def test_flags_that_moved_are_fine_in_their_command():
    assert parse(["meta", "b.epub", "--set", "title=X"]).set == ["title=X"]
    assert parse(["fonts", "f.ttf", "--to-kobo"]).to_reader


@pytest.mark.parametrize("argv", [["b.epub", "--out", "x/"], ["b.epub", "--report"], ["report", "b.epub", "--auto"]])
def test_abbreviations_and_foreign_options_fail(argv):
    with pytest.raises(SystemExit) as stop:
        parse(argv)
    assert stop.value.code == 2
