"""Your own find-and-replace rules: parsing, matching, the checker, the editor and the CLI."""

from __future__ import annotations

import pytest

from samples import HEAD, TAIL, found, make_epub
from sift import cli
from sift.clean.apply import apply_fixes
from sift.clean.cache import scan_key
from sift.clean.rules import EXAMPLE, Rule, parse_rules, rules_file, try_rules
from sift.clean.scan import scan
from sift.common.config import Config
from sift.epub.book import EpubBook
from sift.epub.writer import write_epub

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


def rules(text: str) -> list[Rule]:
    parsed, problems = parse_rules(text)
    assert problems == []
    return parsed


def result(rule_text: str, sample: str) -> str:
    out, changes = try_rules(rules(rule_text), sample)
    return out if changes else sample


def test_example_file_is_valid():
    parsed, problems = parse_rules(EXAMPLE)
    assert problems == [] and len(parsed) == 2


@pytest.mark.parametrize(
    "rule, sample, expected",
    [
        ('find = "[TL]"', "word [TL] word", "word word"),  # deleting takes one space along
        ('find = "[TL]"', "[TL] Start", "Start"),
        ('find = "[TL]"', "end [TL].", "end."),
        ('find = "colour"\nreplace = "color"', "Colour colour", "Colour color"),  # case-sensitive
        ('find = "colour"\nreplace = "color"\nignore_case = true', "Colour", "color"),
        ('find = "Gu"\nreplace = "GU"\nwhole_word = true', "Gu Guard Gu.", "GU Guard GU."),
        ('find = "(\\\\w+)our\\\\b"\nreplace = "\\\\1or"\nregex = true', "colour and favour", "color and favor"),
        ('find = "(?P<w>a+)"\nreplace = "<\\\\g<w>>"\nregex = true', "baa", "b<aa>"),
    ],
)
def test_matching(rule, sample, expected):
    assert result("[[rule]]\n" + rule, sample) == expected


def test_remove_paragraph_only_when_it_is_all_junk():
    junk = rules("[[rule]]\nfind = 'please support.*?[.!]'\nregex = true\nignore_case = true\nremove_paragraph = true")
    assert try_rules(junk, "Please support us!")[0] == ""  # removed
    assert try_rules(junk, "Please support us! Then he left.")[1] == []  # story text: kept


def test_zero_width_characters_are_skipped_while_matching():
    fix = rules('[[rule]]\nfind = "Gu master"\nreplace = "Gu Master"')
    assert try_rules(fix, "a Gu\u200c master\u200c ran")[0] == "a Gu Master\u200c ran"
    junk = rules("[[rule]]\nfind = 'support us!'\nremove_paragraph = true")
    assert try_rules(junk, "\u200csupport\u200c us!\u200c")[0] == ""


def test_rule_fix_and_zero_width_fix_both_apply(tmp_path):
    zw = "\u200c"
    chapter = HEAD + f"<p>The{zw} Gu{zw} master{zw} smiled{zw} at{zw} him.</p>" + TAIL
    book = EpubBook(make_epub(tmp_path / "Zw.epub", ch1=chapter))
    book.load("en")
    issues = scan(
        book, Config(lang="en", spelling=False, rules=rules('[[rule]]\nfind = "Gu master"\nreplace = "Gu Master"'))
    )
    assert found(issues, "user_rule") and found(issues, "zero_width")  # neither hides the other
    apply_fixes([i for i in issues if i.default], book)
    out = tmp_path / "out.epub"
    write_epub(book, out)
    assert "<p>The Gu Master smiled at him.</p>" in EpubBook(out).data["OEBPS/Text/ch1.xhtml"].decode()


@pytest.mark.parametrize(
    "text, message",
    [
        ('[[rule]]\nreplace = "x"', "needs find"),
        ('[[rule]]\nfind = "("\nregex = true', "not a valid regular expression"),
        ('[[rule]]\nfind = "(a)"\nregex = true\nreplace = "\\\\2"', "group the pattern doesn't have"),
        ('[[rule]]\nfind = "a"\nfnid = "b"', "unknown setting(s): fnid"),
        ('[[rule]]\nfind = "a"\nregex = "yes"', "regex must be true or false"),
        ('[[rule]]\nfind = "a"\nbooks = "Rev"', "books must be a list"),
        ('[[rule]]\nname = "Mine"\nfind = "("\nregex = true', 'rule 1 ("Mine")'),
        ("[rules]\nfind = 'a'", "unknown section(s) rules"),
        ("[[rule]\nfind=", "rules.toml"),  # not valid TOML
    ],
)
def test_problems(text, message):
    parsed, problems = parse_rules(text)
    assert parsed == [] and message in problems[0]


def test_bad_rule_is_skipped_good_one_kept():
    parsed, problems = parse_rules('[[rule]]\nfind = "("\nregex = true\n[[rule]]\nfind = "ok"')
    assert [r.find for r in parsed] == ["ok"] and len(problems) == 1


def test_books_patterns():
    r = Rule(name="x", find="x", books=["Reverend*", "*.kepub.epub"])
    assert r.applies_to("Reverend Insanity", "ri.epub")
    assert r.applies_to("Other", "Other.kepub.epub")
    assert not r.applies_to("Shadow Slave", "ss.epub")
    assert Rule(name="x", find="x").applies_to("anything", "any.epub")


@pytest.fixture()
def story(tmp_path):
    book = EpubBook(make_epub(tmp_path / "Story.epub", ch1=STORY))
    book.load("en")
    return book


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


def test_checker_findings_and_apply(story, tmp_path):
    cfg = Config(lang="en", spelling=False, rules=rules(RULES))
    issues = scan(story, cfg)
    by_rule = {}
    for i in found(issues, "user_rule"):
        by_rule.setdefault(i.f.group, []).append(i)
    assert sorted(by_rule) == ["Gu Master", "Support line", "TL notes"]  # "Not this book" skipped
    assert {i.para.meta or i.para.block.tag.endswith("h1") for i in by_rule["TL notes"]} == {False, True}  # titles too
    assert [i.f.op for i in by_rule["Support line"]] == ["remove_block"]  # only the all-junk paragraph
    assert all(not i.default for i in by_rule["Gu Master"]) and len(by_rule["Gu Master"]) == 2
    assert all(i.checker.section == "Your rules" for i in found(issues, "user_rule"))
    applied, skipped = apply_fixes([i for i in issues if i.checker.id == "user_rule" and i.default], story)
    assert not skipped
    out = tmp_path / "out.epub"
    write_epub(story, out)
    text = EpubBook(out).data["OEBPS/Text/ch1.xhtml"].decode()
    assert "<h1>Chapter 1</h1>" in text and "He nodded and left." in text
    assert "on our site" not in text and "Then the rain began" in text
    assert "The Gu master smiled" in text  # not ticked, so not applied


def test_rules_change_the_saved_scan_key(story):
    plain = Config(lang="en", spelling=False)
    with_rules = Config(lang="en", spelling=False, rules=rules(RULES))
    assert scan_key(story.path, plain) != scan_key(story.path, with_rules)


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


async def test_rules_editor(tmp_path):
    from textual.widgets import Input, Static, TextArea

    from sift.tui.library import LibraryApp
    from sift.tui.rules import RulesScreen

    lib = tmp_path / "Books"
    lib.mkdir()
    make_epub(lib / "Story.epub", ch1=STORY)
    app = LibraryApp(lib)
    async with app.run_test(size=(140, 40)) as pilot:
        await pilot.pause()
        await pilot.press("u")
        await pilot.pause()
        screen = app.screen
        assert isinstance(screen, RulesScreen)
        editor = screen.query_one("#editor", TextArea)
        assert editor.text == EXAMPLE and not rules_file().exists()  # example shown, nothing saved yet
        editor.text = RULES + '\n[[rule]]\nname = "Broken"\nfind = "("\nregex = true\n'
        await pilot.pause()
        status = str(screen.query_one("#status", Static).render())
        assert "TL notes" in status and 'rule 5 ("Broken")' in status
        screen.query_one("#sample", Input).value = "He nodded [TL Note: x] and left."
        await pilot.pause()
        assert "He nodded and left." in str(screen.query_one("#result", Static).render())
        await pilot.press("ctrl+t")
        await app.workers.wait_for_complete()
        await pilot.pause()
        counts = str(screen.query_one("#book-result", Static).render())
        assert "TL notes  2 match(es)" in counts and "Not this book  not for this book" in counts
        await pilot.press("escape")  # unsaved: first Esc only warns
        await pilot.pause()
        assert app.screen is screen
        await pilot.press("ctrl+s")
        await pilot.pause()
        assert rules_file().read_text().startswith(RULES)
        await pilot.press("escape")
        await pilot.pause()
        assert not isinstance(app.screen, RulesScreen)


@pytest.mark.parametrize(
    "find, slow",
    [("(a+)+$", True), (r"(\w+\s?)*end", True), ("a+b+", False), ("(a++)+", False), (r"\s*\[TL[^\]]*\]", False)],
)
def test_nested_repeats_get_a_warning(find, slow, capsys, tmp_path):
    rule = rules(f"[[rule]]\nfind = '{find}'\nregex = true")[0]
    assert bool(rule.warning) == slow  # a warning, not a problem: the rule still runs
    src = make_epub(tmp_path / "Tiny.epub", ch1=HEAD + "<p>x</p>" + TAIL)  # a real book could take minutes
    path = tmp_path / "r.toml"
    path.write_text(f"[[rule]]\nfind = '{find}'\nregex = true\n")
    assert cli.main([str(src), "--test-rules", "--rules", str(path)]) == 0
    assert ("can make matching take hours" in capsys.readouterr().err) == slow
