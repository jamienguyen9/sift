"""Proofreading fix lists: paragraph IDs, loading a list, sift text."""

from __future__ import annotations

import json
import re

import pytest

from samples import HEAD, TAIL, make_epub
from sift.clean.fixlist import load_fixes, numbered
from sift.clean.replay import para_hash
from sift.cli import main
from sift.common.errors import EpubError
from sift.epub.book import EpubBook

ID = "3:0af21faab028"


def load(tmp_path, body):
    book = EpubBook(make_epub(tmp_path / "b.epub", ch1=HEAD + body + TAIL))
    book.load("en")
    return book


def write_list(tmp_path, *lines):
    path = tmp_path / "f.jsonl"
    path.write_bytes("\r\n".join(lines).encode())
    return path


def test_ids_are_numbered_hashes_of_body_paragraphs(tmp_path):
    book = load(tmp_path, "<p>One  two.</p><p> </p><p>One  two.</p>")
    rows = [(i, t) for i, p, t in numbered(book) if t == "One two."]
    (a, _), (b, _) = rows
    assert a != b and a.split(":")[1] == b.split(":")[1] == para_hash("One  two.")


def test_numbering_starts_at_one_and_skips_blank_paragraphs(tmp_path):
    book = load(tmp_path, "<p>\u00a0</p><p>\u200b</p><p> A<br/>b\u200b c. </p><p>D.</p>")
    rows = list(numbered(book))[:2]
    assert [(i.split(":")[0], t) for i, _, t in rows] == [("1", "A b c."), ("2", "D.")]


def test_load_fixes_counts_bad_lines_and_keeps_the_rest(tmp_path):
    good = '{"id": "3:0af21faab028", "find": "a", "replace": "b", "sure": true}'
    lines = [
        "\ufeff" + good,
        "",
        "[1]",
        "not json",
        '{"id": "x", "find": "a", "replace": "b"}',
        '{"id": "3:0af21faab028", "find": 5, "replace": "b"}',
        good,
        '{"id": "4:0af21faab028", "kind": "join"}',
    ]
    path = write_list(tmp_path, *lines)
    fixes = load_fixes(path)
    assert [(e.op, e.sure) for e in fixes.entries] == [("replace", True), ("join", False)]
    assert len(fixes.problems) == 4
    assert [p.split(":")[0] for p in fixes.problems] == ["line 3", "line 4", "line 5", "line 6"]
    with pytest.raises(EpubError):
        load_fixes(tmp_path / "missing.jsonl")


@pytest.mark.parametrize(
    "fields",
    [
        {"find": "", "replace": "b"},
        {"find": "a"},
        {"find": "a", "replace": None},
        {"find": "a", "replace": "b", "kind": 3},
        {"find": "a", "replace": "\ud800"},
        {"kind": "Join"},
    ],
)
def test_a_line_with_a_bad_field_is_a_problem(tmp_path, fields):
    fixes = load_fixes(write_list(tmp_path, json.dumps({"id": ID, **fields})))
    assert fixes.entries == [] and fixes.problems[0].startswith("line 1: ")


def test_entry_fields_and_defaults(tmp_path):
    lines = [
        json.dumps({"id": ID, "find": "a\u2028b", "replace": "", "sure": "yes"}, ensure_ascii=False),
        json.dumps({"id": ID, "kind": "remove", "sure": True}),
        json.dumps({"id": ID, "find": "a", "replace": "b", "kind": "join" + "x" * 60}),
    ]
    fixes = load_fixes(write_list(tmp_path, *lines))
    text, gone, long = fixes.entries
    assert (text.line, text.number, text.hash, text.kind, text.sure) == (1, 3, "0af21faab028", "fix", False)
    assert (text.find, text.replace) == ("a\u2028b", "")
    assert (gone.op, gone.sure, gone.find, gone.replace) == ("remove", True, "", "")
    assert long.op == "replace" and len(long.kind) == 40
    assert fixes.problems == []


def test_digest_follows_the_file(tmp_path):
    one = load_fixes(write_list(tmp_path, json.dumps({"id": ID, "kind": "join"}))).digest
    two = load_fixes(write_list(tmp_path, json.dumps({"id": ID, "kind": "remove"}))).digest
    assert one and one != two


def test_a_list_that_is_not_utf8_cannot_be_read(tmp_path):
    path = tmp_path / "f.jsonl"
    path.write_bytes(b'{"find": "caf\xe9"}')
    with pytest.raises(EpubError):
        load_fixes(path)


def test_sift_text_prints_id_tab_text(tmp_path, capsys):
    path = make_epub(tmp_path / "b.epub")
    assert main(["text", str(path)]) == 0
    first = capsys.readouterr().out.splitlines()[0]
    assert re.fullmatch(r"1:[0-9a-f]{12}\t.+", first)


def test_sift_text_prints_brackets_as_they_are(tmp_path, capsys):
    path = make_epub(tmp_path / "b.epub", ch1=HEAD + "<p>[bold] You gained [Memory].</p>" + TAIL)
    assert main(["text", str(path)]) == 0
    assert "\t[bold] You gained [Memory].\n" in capsys.readouterr().out


def test_sift_text_needs_a_book(tmp_path, capsys):
    assert main(["text", str(tmp_path / "no.epub")]) == 2
    bad = tmp_path / "bad.epub"
    bad.write_bytes(b"not a zip")
    assert main(["text", str(bad)]) == 1
    assert capsys.readouterr().out == ""
