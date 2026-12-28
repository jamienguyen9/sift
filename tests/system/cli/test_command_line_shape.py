"""The command line's shape: one command per kind of run, the sift BOOK shortcut, hints for removed flags."""

from __future__ import annotations

import pytest

from samples import CH1, make_chapters_epub, make_epub
from sift import cli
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


def test_a_hinted_mistake_writes_nothing(tmp_path, capsys):
    book = make_chapters_epub(tmp_path / "Road.epub", 6)
    with pytest.raises(SystemExit) as stop:  # argparse stops the run, as for any usage error
        cli.main([str(book), "--split", "every 2"])
    assert stop.value.code == 2
    assert "--split is now: sift split BOOK RANGES" in capsys.readouterr().err
    assert sorted(p.name for p in tmp_path.iterdir()) == ["Road.epub"]


def test_shortcut_auto_cleans(tmp_path):
    book = make_epub(tmp_path / "b.epub", ch1=CH1)
    assert cli.main(["--auto", str(book), "--no-spelling"]) == 0 and (tmp_path / "b.fixed.epub").is_file()


def test_library_refuses_a_file_as_folder(tmp_path, capsys):
    f = tmp_path / "x.txt"
    f.write_text("")
    assert cli.main(["library", str(f)]) == 2 and "Not a folder" in capsys.readouterr().err


def test_cache_clear(capsys):
    assert cli.main(["cache", "clear"]) == 0 and capsys.readouterr().out.startswith("Deleted ")


def test_unknown_theme_names_the_themes_command(capsys):
    assert cli.main(["--theme", "nope"]) == 2 and "Run sift themes" in capsys.readouterr().err


def test_several_books_need_auto(tmp_path, capsys):
    a, b = make_epub(tmp_path / "a.epub", ch1=CH1), make_epub(tmp_path / "b.epub", ch1=CH1)
    assert cli.main(["clean", str(a), str(b)]) == 2 and "add --auto" in capsys.readouterr().err


def test_fonts_needs_paths_or_list_but_not_both(capsys):
    assert cli.main(["fonts"]) == 2 and "needs font files" in capsys.readouterr().err
    assert cli.main(["fonts", "a.ttf", "--list"]) == 2 and "takes no font files" in capsys.readouterr().err


def test_forget_takes_no_folder(tmp_path, capsys):
    assert cli.main(["library", str(tmp_path), "--forget"]) == 2 and "takes no folder" in capsys.readouterr().err


@pytest.mark.parametrize(
    "argv, hint",
    [
        (["book.epub", "--split=every 500"], "--split is now: sift split BOOK RANGES"),  # argparse reads it as a book
        (["book.epub", "--set=title=My Book"], "--set is now: sift meta BOOK --set FIELD=VALUE"),
        (["--dir=My Books"], "--dir is now: sift library DIR"),
    ],
)
def test_removed_flags_with_spaced_values_still_get_their_hint(argv, hint, capsys):
    with pytest.raises(SystemExit) as stop:
        parse(argv)
    assert stop.value.code == 2 and capsys.readouterr().err.strip().endswith(hint)


def test_a_book_without_the_epub_extension_cleans(tmp_path):
    book = tmp_path / "Book"  # the launcher passes files matched by type, not by name
    book.write_bytes(b"")
    assert parse([str(book)]).command == "clean"
    assert parse(["--rules", str(book)]).command == "library"  # an option's value is not a book


def test_only_sift_library_sets_the_folder(tmp_path, capsys):
    for argv in ([str(tmp_path)], ["typo.epbu"]):  # a folder or a mistyped book must not become your library
        with pytest.raises(SystemExit) as stop:
            parse(argv)
        assert stop.value.code == 2 and "sift library DIR" in capsys.readouterr().err
    assert parse(["library", str(tmp_path)]).dir == str(tmp_path)


def test_options_that_would_be_ignored_are_refused(tmp_path, capsys):
    a, b = make_epub(tmp_path / "a.epub", ch1=CH1), make_epub(tmp_path / "b.epub", ch1=CH1)
    assert cli.main(["clean", "--auto", str(a), str(b), "-o", str(tmp_path / "one.epub")]) == 2
    assert "-o names one file" in capsys.readouterr().err
    assert cli.main(["clean", str(a), "--format", "kepub"]) == 2
    assert "--format needs --auto" in capsys.readouterr().err
    assert sorted(p.name for p in tmp_path.glob("*.epub")) == ["a.epub", "b.epub"]  # nothing written
    out = tmp_path / "out"
    assert cli.main(["clean", "--auto", "--no-spelling", str(a), str(b), "-o", f"{out}/"]) == 0  # a folder is fine
    assert sorted(p.name for p in out.glob("*.epub")) == ["a.fixed.epub", "b.fixed.epub"]
