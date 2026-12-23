"""LanguageTool result mapping (no Java needed)."""

from __future__ import annotations

from collections import defaultdict

from samples import make_epub, para_with
from sift.checkers.grammar import Grammar
from sift.common.config import Config
from sift.epub.book import EpubBook


def test_grammar_mapping_rejects_drifted_offsets(scanned):
    book, cfg, _ = scanned
    g = Grammar()
    g.results = {}
    g.results = defaultdict(list)
    para = para_with(book, "recieve")

    class M:
        def __init__(self, off, length, matched):
            self.offset, self.error_length, self.rule_id = off, length, "SOME_RULE"
            self.category, self.message, self.replacements = "GRAMMAR", "msg", ["x"]
            self.matched_text = matched

    g._map(M(0, 2, "He"), para.text, [0], [para], cfg)
    g._map(M(0, 2, "Zz"), para.text, [0], [para], cfg)  # drifted: rejected
    assert len(g.results[id(para)]) == 1


def test_only_safe_grammar_rules_are_ticked_and_comma_style_is_hidden(tmp_path):
    text = "He casted the spell. Yes Yes. He didn't had time. Your bluffing won't work, and she left."
    book = EpubBook(make_epub(tmp_path / "g.epub", ch1=f"<html><body><p>{text}</p></body></html>"))
    book.load("en")
    para = book.docs[0].paragraphs[0]
    g = Grammar()
    g.results = defaultdict(list)

    class M:
        def __init__(self, word, rule, rep, category="GRAMMAR"):
            self.offset, self.error_length, self.matched_text = text.index(word), len(word), word
            self.rule_id, self.category, self.message, self.replacements = rule, category, "msg", [rep]

    for m in (
        M("casted", "CASTED", "cast"),
        M("had", "DID_BASEFORM", "have"),
        M("Yes Yes", "OK_OK_COMMA", "Yes, Yes"),  # style: hidden
        M("work,", "COMMA_COMPOUND_SENTENCE", "work"),  # hidden
        M("Your", "YOUR", "You're"),  # wrong here: listed, never ticked
        M("casted", "CASTED", "cast the"),  # a safe rule, but not one word for one: unticked
    ):
        g._map(m, text, [0], [para], Config(lang="en"))
    got = [(f.replacement, f.default) for f in g.results[id(para)]]
    assert got == [("cast", True), ("have", True), ("You're", False), ("cast the", False)]


def test_wrong_word_rules_are_ticked_without_lt_spelling(tmp_path):
    text = (
        "Well, of cause. It took along time. Its late, said Zarq. Look at you go. You cant try to kill me. "
        "What do people have? He had too clean of a record. "
        "He could loose an arrow."
    )
    book = EpubBook(make_epub(tmp_path / "w.epub", ch1=f"<html><body><p>{text}</p></body></html>"))
    book.load("en")
    para = book.docs[0].paragraphs[0]
    g = Grammar()
    g.results = defaultdict(list)

    class M:
        def __init__(self, phrase, word, rule, reps, category):
            self.offset, self.error_length, self.matched_text = text.index(phrase) + phrase.index(word), len(word), word
            self.rule_id, self.category, self.message, self.replacements = rule, category, "msg", reps

    for m in (
        M("of cause", "of cause", "CAUSE_COURSE", ["of course"], "CONFUSED_WORDS"),
        M("along time", "along time", "ALONG_TIME", ["a long time"], "TYPOS"),
        M("Its late", "Its", "IT_IS", ["It's"], "GRAMMAR"),  # not a trusted rule: listed, unticked
        M("Zarq", "Zarq", "MORFOLOGIK_RULE_EN_US", ["Zara"], "TYPOS"),  # LT spelling stays hidden
        M("of cause", "cause", "CAUSE_COURSE", [], "CONFUSED_WORDS"),  # nothing to replace with: unticked
        # Wrong on a real book: listed, unticked.
        M("at you go", "you", "YOUR_YOU_2", ["your"], "TYPOS"),
        M("You cant try", "cant", "CANT", ["can't"], "TYPOS"),
        M("have", "have", "SENT_START_THEM", ["to"], "TYPOS"),
        M("do people", "do", "DO_TO", ["to"], "CONFUSED_WORDS"),
        M("had too clean", "too", "HAD_TOO", ["to"], "GRAMMAR"),
        M("loose an arrow", "loose", "LOOSE_LOSE", ["lose"], "CONFUSED_WORDS"),  # valid prose
    ):
        g._map(m, text, [0], [para], Config(lang="en"))
    got = [(f.replacement, f.default) for f in g.results[id(para)]]
    listed = [(r, False) for r in ("It's", None, "your", "can't", "to", "to", "to", "lose")]
    assert got == [("of course", True), ("a long time", True), *listed]
