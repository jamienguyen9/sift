"""Your own find-and-replace rules: parsing, matching and the checker."""

from __future__ import annotations

import pytest

from samples import HEAD, TAIL, found, make_epub
from sift import cli
from sift.clean import rules as rules_module
from sift.clean.apply import apply_fixes
from sift.clean.cache import load_scan, save_scan, scan_key
from sift.clean.replay import Decisions, para_hash, replay
from sift.clean.rules import EXAMPLE, Rule, matches, parse_rules, try_rules
from sift.clean.scan import scan
from sift.common.config import Config
from sift.epub.book import EpubBook
from sift.epub.writer import write_epub
from timing import assert_no_slower, timed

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
    assert cli.main(["rules", str(src), "--rules", str(path)]) == 0
    assert ("can make matching take hours" in capsys.readouterr().err) == slow


def test_the_slow_pattern_check_still_has_pythons_regex_parser():
    # it uses a private part of Python (re._parser); a release that moves it must fail here, not go quiet
    assert rules_module.sre_parse is not None
    assert rules_module.nested_repeat("(a+)+") and not rules_module.nested_repeat("a+b+")


def test_a_word_split_by_invisible_characters_still_matches():
    rule = parse_rules('[[rule]]\nfind = "Gunalug"\nreplace = "Gunlaug"\n')[0][0]
    assert matches(rule, "Lord Guna\u200blug spoke.") == [(5, 13, "Gunlaug")]


def test_rules_that_find_nothing_cost_little():
    rule = parse_rules('[[rule]]\nfind = "Gunalug"\nreplace = "Gunlaug"\nwhole_word = true\n')[0][0]
    text = "The story goes on without that name. " * 60

    def run(sample):
        return lambda: [matches(rule, sample) for _ in range(20000)]

    assert_no_slower(timed(run(text))[0], timed(run(""))[0])


def _scan_with_rules(path, body, toml):
    book = EpubBook(make_epub(path, ch1=HEAD + body + TAIL))
    book.load("en")
    cfg = Config(lang="en", rules=parse_rules(toml)[0])
    return book, scan(book, cfg)


def test_a_rule_matches_text_that_another_fix_changes(tmp_path):
    book, issues = _scan_with_rules(
        tmp_path / "t.epub",
        "<p>He heard it... Scarry. That was all.</p>",
        '[[rule]]\nfind = "\u2026 Scarry."\nreplace = "\u2026 Scary."\n',
    )
    applied, skipped = apply_fixes([i for i in issues if i.default], book)
    assert not skipped
    write_epub(book, tmp_path / "out.epub")
    fixed = EpubBook(tmp_path / "out.epub")
    fixed.load("en")
    text = " ".join(p.text for d in fixed.docs for p in d.paragraphs)
    assert "He heard it\u2026 Scary. That was all." in text


def test_an_unticked_rule_leaves_the_other_fix_in_place(tmp_path):
    _, issues = _scan_with_rules(
        tmp_path / "t.epub",
        "<p>He heard it... Scarry. That was all.</p>",
        '[[rule]]\nfind = "\u2026 Scarry."\nreplace = "\u2026 Scary."\nselected = false\n',
    )
    assert not found(issues, "user_rule")
    assert any(i.original == "..." and i.default for i in issues)


SCARRY = "<p>He heard it... Scarry. That was all.</p>"
SCARY = '[[rule]]\nfind = "\u2026 Scarry."\nreplace = "\u2026 Scary."\n'


def _cleaned(book, chosen, path):
    applied, skipped = apply_fixes(chosen, book)
    assert not skipped
    write_epub(book, path)
    fixed = EpubBook(path)
    fixed.load("en")
    return " ".join(p.text for d in fixed.docs for p in d.paragraphs)


def test_without_the_rule_the_fixes_it_included_still_apply(tmp_path):
    book, issues = _scan_with_rules(tmp_path / "t.epub", SCARRY, SCARY)
    chosen = [i for i in issues if i.default and i.checker.id != "user_rule"]
    assert "He heard it\u2026 Scarry." in _cleaned(book, chosen, tmp_path / "out.epub")


def test_a_typed_fix_beats_the_rule_that_includes_it(tmp_path):
    book, issues = _scan_with_rules(tmp_path / "t.epub", SCARRY, SCARY)
    next(i for i in issues if i.original == "...").custom = "!"
    chosen = [i for i in issues if i.default]
    assert "He heard it! Scarry." in _cleaned(book, chosen, tmp_path / "out.epub")


def test_saved_scan_keeps_ids_and_what_a_rule_includes(tmp_path):
    book, issues = _scan_with_rules(tmp_path / "t.epub", SCARRY + "<p>It was the the end.</p>", SCARY)
    assert [i.id for i in issues] == list(range(len(issues)))
    save_scan("k", issues, [])
    loaded = load_scan("k", book, Config(lang="en", rules=parse_rules(SCARY)[0]))
    assert [(i.id, i.original, [c.id for c in i.covers]) for i in loaded] == [
        (i.id, i.original, [c.id for c in i.covers]) for i in issues
    ]


def test_a_newer_download_does_not_ask_again_about_included_fixes(tmp_path):
    _, issues = _scan_with_rules(tmp_path / "t.epub", SCARRY, SCARY)
    rule = next(i for i in issues if i.checker.id == "user_rule")
    decided = Decisions(seen={para_hash(rule.para.text)}, declined=set())
    decided.add(para_hash(rule.para.text), "user_rule", "replace", rule.original, rule.replacement)
    chosen, new = replay(issues, decided)
    assert {c.id for c in rule.covers} <= chosen and not {c.id for c in rule.covers} & {i.id for i in new}


def test_a_rule_leaves_invisible_character_removal_alone(tmp_path):
    body = "<p>He\u200b\u200b he\u200bard it... Scarry. That\u200b was\u200b all.</p>"
    book, issues = _scan_with_rules(tmp_path / "t.epub", body, SCARY)
    assert "\u200b" not in _cleaned(book, [i for i in issues if i.default], tmp_path / "out.epub")


def test_a_paragraph_that_cannot_be_removed_keeps_its_fixes(tmp_path):
    toml = '[[rule]]\nfind = "He heard it\u2026 Scarry. That was all."\nremove_paragraph = true\n'
    book, issues = _scan_with_rules(tmp_path / "t.epub", SCARRY.replace("<p>", '<p id="x">'), toml)
    assert "He heard it\u2026 Scarry." in _cleaned(book, [i for i in issues if i.default], tmp_path / "out.epub")


def test_a_rule_that_reverses_a_fix_wins(tmp_path):
    toml = '[[rule]]\nfind = "\u2026"\nreplace = "..."\n'
    book, issues = _scan_with_rules(tmp_path / "t.epub", SCARRY, toml)
    assert "He heard it... Scarry." in _cleaned(book, [i for i in issues if i.default], tmp_path / "out.epub")
