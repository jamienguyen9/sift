"""Command-line options for your rules and for Kobo fonts."""

from __future__ import annotations

import pytest

from font_samples import make_family
from samples import HEAD, TAIL, make_epub
from sift import cli
from sift.device.kobo import KOBO_ENV, Kobo

STORY = (
    HEAD
    + """
<h1>Chapter 1 [TL Note: draft]</h1>
<p>He nodded [TL Note: a pun on his name] and left.</p>
<p>Please support the translator on our site!</p>
<p>Please support the translator. Then the rain began.</p>
<p>The Gu master smiled. A Gu master knows. Guard the gate.</p>
<p>Colour and favour.</p>
"""
    + TAIL
)


RULES = """
[[rule]]
name = "TL notes"
find = '\\s*\\[TL Note:[^\\]]*\\]'
regex = true
titles = true

[[rule]]
name = "Support line"
find = 'please support the translators?[^.!?]*[.!?]'
regex = true
ignore_case = true
remove_paragraph = true

[[rule]]
name = "Gu Master"
find = "Gu master"
replace = "Gu Master"
selected = false
books = ["T*"]

[[rule]]
name = "Not this book"
find = "Colour"
replace = "Color"
books = ["Shadow*"]
"""


def test_cli_rules(tmp_path, capsys):
    src = make_epub(tmp_path / "Story.epub", ch1=STORY)
    rules_path = tmp_path / "my-rules.toml"
    rules_path.write_text(RULES + '\n[[rule]]\nfind = "("\nregex = true\n')
    assert cli.main([str(src), "--test-rules", "--rules", str(rules_path)]) == 1  # 1: a rule has a problem
    out = capsys.readouterr()
    assert "TL notes: 2 match(es)" in out.out and "[removed: Please support the translator on our site!]" in out.out
    assert "Not this book: not for this book" in out.out and "not a valid regular expression" in out.err
    assert cli.main([str(src), "--report-only", "--no-spelling", "--rules", str(rules_path)]) == 0
    report = capsys.readouterr().out
    assert "== Your rules ==" in report and "rule 5" in report  # the broken rule is a warning, not a crash
    assert cli.main([str(src), "--report-only", "--no-spelling", "--rules", str(rules_path), "--no-rules"]) == 0
    assert "== Your rules ==" not in capsys.readouterr().out
    assert cli.main([str(src), "--test-rules"]) == 0  # no rules file yet
    assert "No rules to test" in capsys.readouterr().out


@pytest.fixture()
def kobo(tmp_path, monkeypatch):
    root = tmp_path / "KOBOeReader"
    (root / ".kobo").mkdir(parents=True)
    monkeypatch.setenv(KOBO_ENV, str(root))
    return Kobo(root, root.name)


def test_cli_fonts(tmp_path, kobo, monkeypatch, capsys):
    make_family(tmp_path / "src")
    assert cli.main(["--fonts", str(tmp_path / "src")]) == 0
    assert "Test Serif: Regular, Italic, Bold, BoldItalic; kerning: GPOS" in capsys.readouterr().out
    assert cli.main(["--fonts", str(tmp_path / "src"), "--out", str(tmp_path / "out")]) == 0
    assert len(list((tmp_path / "out").glob("KFTestSerif-*.ttf"))) == 4
    monkeypatch.setattr(cli, "eject", lambda k: (True, "ejected"))
    assert cli.main(["--fonts", str(tmp_path / "src"), "--to-kobo", "--no-kobo-fix"]) == 0
    assert sorted(p.name for p in (kobo.root / "fonts").iterdir())[0] == "TestSerif-Bold.ttf"
    assert cli.main(["--kobo-fonts"]) == 0
    assert "Test Serif: TestSerif-Bold.ttf" in capsys.readouterr().out
    assert cli.main(["--fonts", str(tmp_path / "nothing-here")]) == 1
