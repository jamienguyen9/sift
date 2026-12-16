"""sift join: several parts of one story into one book, written next to the first part."""

from __future__ import annotations

import pytest

from samples import make_part_epub
from sift import cli


def test_cli_join_writes_next_to_the_first_part_and_keeps_the_parts(tmp_path, capsys):
    a, b = make_part_epub(tmp_path / "a.epub", 1, 5), make_part_epub(tmp_path / "b.epub", 4, 8)
    before = {p: p.read_bytes() for p in (a, b)}
    assert cli.main(["join", str(b), str(a)]) == 0
    out = tmp_path / "Long Road.epub"
    assert out.is_file() and all(p.read_bytes() == d for p, d in before.items())
    printed = capsys.readouterr().out
    assert "2 repeated chapters left out" in printed and "Long Road.epub" in printed


def test_cli_join_takes_a_title(tmp_path):
    a, b = make_part_epub(tmp_path / "a.epub", 1, 3), make_part_epub(tmp_path / "b.epub", 4, 6)
    assert cli.main(["join", str(a), str(b), "--title", "The Whole Road"]) == 0
    assert (tmp_path / "The Whole Road.epub").is_file()


def test_cli_join_never_overwrites(tmp_path):
    a, b = make_part_epub(tmp_path / "a.epub", 1, 3), make_part_epub(tmp_path / "b.epub", 4, 6)
    (tmp_path / "Long Road.epub").write_bytes(b"mine")
    assert cli.main(["join", str(a), str(b)]) == 0
    assert (tmp_path / "Long Road.epub").read_bytes() == b"mine"
    assert (tmp_path / "Long Road (2).epub").is_file()


def test_cli_join_with_another_mode_exits_2(tmp_path, capsys):
    a, b = make_part_epub(tmp_path / "a.epub", 1, 3), make_part_epub(tmp_path / "b.epub", 4, 6)
    with pytest.raises(SystemExit) as stop:
        cli.main(["join", str(a), str(b), "--split", "every 2"])
    assert stop.value.code == 2 and "--split is now: sift split BOOK RANGES" in capsys.readouterr().err
    assert sorted(p.name for p in tmp_path.iterdir()) == ["a.epub", "b.epub"]


def test_cli_join_needs_two_books(tmp_path, capsys):
    a = make_part_epub(tmp_path / "a.epub", 1, 3)
    assert cli.main(["join", str(a)]) == 2
    assert "two" in capsys.readouterr().err
    assert cli.main(["join", str(a), str(tmp_path / "missing.epub")]) == 2


def test_kepub_parts_give_a_kepub(tmp_path):
    a = make_part_epub(tmp_path / "a.kepub.epub", 1, 3)
    b = make_part_epub(tmp_path / "b.kepub.epub", 4, 6)
    assert cli.main(["join", str(a), str(b)]) == 0
    assert (tmp_path / "Long Road.kepub.epub").is_file()
