"""Your own find-and-replace rules: parsing, matching and the checker."""

from __future__ import annotations

import pytest

from samples import HEAD, TAIL, found, make_epub
from sift import cli
from sift.clean import rules as rules_module
from sift.clean.apply import apply_fixes
from sift.clean.rules import EXAMPLE, Rule, matches, parse_rules, try_rules
from sift.common.config import Config
from sift.detect.cache import load_scan, save_scan, scan_key
from sift.detect.scan import scan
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


class Unread(str):
    """A text that must not be walked character by character."""

    def __iter__(self):
        raise AssertionError("walked the text one character at a time")


class NeverRun:
    """Stands in for a rule's pattern, which must not be run."""

    def finditer(self, text):
        raise AssertionError("ran the pattern on text without the word")


def test_rules_that_find_nothing_cost_little():
    # Most paragraphs match no rule. What keeps that cheap is checked directly: no clock to be flaky.
    rule = parse_rules('[[rule]]\nfind = "Gunalug"\nreplace = "Gunlaug"\nwhole_word = true\n')[0][0]
    rule.rx = NeverRun()
    assert matches(rule, Unread("The story goes on without that name.")) == []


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
    assert not any(i.default for i in found(issues, "user_rule"))
    assert any(i.original == "..." and i.default for i in issues)


SCARRY = "<p>He heard it... Scarry. That was all.</p>"
SCARY = '[[rule]]\nfind = "\u2026 Scarry."\nreplace = "\u2026 Scary."\n'


def _cleaned(book, chosen, path):
    applied, skipped = apply_fixes(chosen, book)
    write_epub(book, path)
    fixed = EpubBook(path)
    fixed.load("en")
    return " ".join(p.text for d in fixed.docs for p in d.paragraphs), applied, skipped


def _picked(issues):
    return [i for i in issues if i.default]


def test_without_the_rule_the_other_fix_still_applies(tmp_path):
    book, issues = _scan_with_rules(tmp_path / "t.epub", SCARRY, SCARY)
    chosen = [i for i in _picked(issues) if i.checker.id != "user_rule"]
    assert "He heard it\u2026 Scarry." in _cleaned(book, chosen, tmp_path / "out.epub")[0]


def test_a_fix_you_untick_is_not_applied_by_a_rule(tmp_path):
    book, issues = _scan_with_rules(tmp_path / "t.epub", SCARRY, SCARY)
    text, _, skipped = _cleaned(book, [i for i in _picked(issues) if i.original != "..."], tmp_path / "out.epub")
    assert "He heard it... Scarry." in text and "no longer matches" in skipped[0]


def test_a_removing_rule_needs_the_fix_it_matched_on(tmp_path):
    toml = '[[rule]]\nfind = "He heard it\u2026 Scarry. That was all."\nremove_paragraph = true\n'
    book, issues = _scan_with_rules(tmp_path / "t.epub", SCARRY, toml)
    chosen = [i for i in _picked(issues) if i.original != "..."]
    assert "That was all." in _cleaned(book, chosen, tmp_path / "out.epub")[0]


def test_a_rule_includes_a_fix_you_typed(tmp_path):
    book, issues = _scan_with_rules(tmp_path / "t.epub", SCARRY, SCARY)
    next(i for i in issues if i.original == "...").custom = "!"
    text, _, skipped = _cleaned(book, _picked(issues), tmp_path / "out.epub")
    assert "He heard it! Scarry." in text and len(skipped) == 1


def test_a_suggestion_you_tick_is_never_lost(tmp_path):
    toml = '[[rule]]\nfind = "Wait\u2026 he said -"\nreplace = "Wait\u2026 she said -"\n'
    book, issues = _scan_with_rules(tmp_path / "t.epub", "<p>Wait... he said - now go.</p>", toml)
    dash = next(i for i in issues if i.checker.id == "dash_style")
    text, _, skipped = _cleaned(book, _picked(issues) + [dash], tmp_path / "out.epub")
    assert dash.replacement.strip() in text and "he said - now" not in text and skipped


def test_two_rules_on_the_same_fixed_text_keep_the_other_fix(tmp_path):
    toml = (
        '[[rule]]\nfind = "\u2026 two three"\nreplace = "\u2026 2 3"\n'
        '[[rule]]\nfind = "three \u2014 four"\nreplace = "3 \u2014 four"\n'
    )
    book, issues = _scan_with_rules(tmp_path / "t.epub", "<p>one... two three -- four</p>", toml)
    assert "one\u2026 2 3\u2014four" in _cleaned(book, _picked(issues), tmp_path / "out.epub")[0].replace(
        " \u2014 ", "\u2014"
    )


def test_a_rule_for_the_end_of_a_paragraph_matches_once_the_ad_is_cut(tmp_path):
    toml = "[[rule]]\nfind = 'early$'\nreplace = 'late.'\nregex = true\n"
    book, issues = _scan_with_rules(tmp_path / "t.epub", "<p>He left early Read first at meownovel.com.</p>", toml)
    assert "He left late." in _cleaned(book, _picked(issues), tmp_path / "out.epub")[0]


def test_applied_fixes_are_the_ones_you_picked(tmp_path):
    book, issues = _scan_with_rules(tmp_path / "t.epub", SCARRY, SCARY)
    chosen = _picked(issues)
    text, applied, skipped = _cleaned(book, chosen, tmp_path / "out.epub")
    assert "He heard it\u2026 Scary." in text and not skipped
    assert sorted(i.id for i in applied) == sorted(i.id for i in chosen)


def test_a_rule_still_applies_from_a_saved_scan(tmp_path):
    path = tmp_path / "t.epub"
    _, issues = _scan_with_rules(path, SCARRY + "<p>It was the the end.</p>", SCARY)
    assert [i.id for i in issues] == list(range(len(issues)))
    save_scan("k", issues, [])
    book = EpubBook(path)
    book.load("en")
    loaded = load_scan("k", book, Config(lang="en", rules=parse_rules(SCARY)[0]))
    assert "He heard it\u2026 Scary." in _cleaned(book, _picked(loaded), tmp_path / "out.epub")[0]


def test_a_rule_leaves_invisible_character_removal_alone(tmp_path):
    body = "<p>He\u200b\u200b he\u200bard it... Scarry. That\u200b was\u200b all.</p>"
    book, issues = _scan_with_rules(tmp_path / "t.epub", body, SCARY)
    assert "\u200b" not in _cleaned(book, _picked(issues), tmp_path / "out.epub")[0]


def test_a_paragraph_that_cannot_be_removed_keeps_its_fixes(tmp_path):
    toml = '[[rule]]\nfind = "He heard it\u2026 Scarry. That was all."\nremove_paragraph = true\n'
    book, issues = _scan_with_rules(tmp_path / "t.epub", SCARRY.replace("<p>", '<p id="x">'), toml)
    assert "He heard it\u2026 Scarry." in _cleaned(book, _picked(issues), tmp_path / "out.epub")[0]


def test_a_rule_that_reverses_a_fix_wins(tmp_path):
    toml = '[[rule]]\nfind = "\u2026"\nreplace = "..."\n'
    book, issues = _scan_with_rules(tmp_path / "t.epub", SCARRY, toml)
    assert "He heard it... Scarry." in _cleaned(book, _picked(issues), tmp_path / "out.epub")[0]


HEARD = '[[rule]]\nfind = "heard it\\u2026 Scarry"\nreplace = "heard it\\u2026 Scary"\n'


def test_typing_over_a_rule_match_keeps_what_you_typed(tmp_path):
    book, issues = _scan_with_rules(tmp_path / "t.epub", SCARRY, HEARD)
    next(i for i in issues if i.checker.id == "user_rule").custom = "TYPED"
    chosen = _picked(issues)
    text, applied, skipped = _cleaned(book, chosen, tmp_path / "out.epub")
    assert "He TYPED. That was all." in text and not skipped and len(applied) == len(chosen)


def test_an_unticked_rule_does_not_hide_a_ticked_one(tmp_path):
    toml = '[[rule]]\nfind = "\\u2026 Scarry"\nreplace = "\\u2026 Scared"\nselected = false\n' + SCARY
    book, issues = _scan_with_rules(tmp_path / "t.epub", SCARRY, toml)
    assert "He heard it\u2026 Scary." in _cleaned(book, _picked(issues), tmp_path / "out.epub")[0]


def test_a_match_on_text_another_rule_changed_is_not_offered(tmp_path):
    toml = '[[rule]]\nfind = "end. "\nreplace = "close. "\n[[rule]]\nfind = " Then"\nreplace = " So"\n'
    _, issues = _scan_with_rules(tmp_path / "t.epub", "<p>It was the end.Then we left.</p>", toml)
    assert [i.original for i in found(issues, "user_rule") if i.original == "Then "] == []


def test_a_report_only_finding_does_not_hide_a_rule(tmp_path):
    body = "<p>He said d\u00c3\u00a9\u00c3 and left... quickly.</p>"
    toml = '[[rule]]\nfind = "d\\u00c3\\u00a9\\u00c3 and left\\u2026"\nreplace = "so\\u2026"\n'
    _, issues = _scan_with_rules(tmp_path / "t.epub", body, toml)
    assert any(i.checker.id == "mojibake" and i.replacement is None for i in issues)
    assert found(issues, "user_rule")


def test_applying_many_rule_matches_in_one_paragraph_stays_quick(tmp_path):
    toml = '[[rule]]\nfind = "\\u2026 room"\nreplace = "\\u2026 hall"\n[[rule]]\nfind = "quiet"\nreplace = "calm"\n'

    def run(body, name):
        book, issues = _scan_with_rules(tmp_path / name, body, toml)
        return timed(lambda: apply_fixes(_picked(issues), book))[0]

    assert_no_slower(
        run("<p>" + "A quiet... room. " * 6000 + "</p>", "a.epub"), run("<p>A quiet... room. </p>" * 6000, "b.epub")
    )
