"""LanguageTool result mapping (no Java needed)."""

from __future__ import annotations

from collections import defaultdict

from samples import para_with
from sift.checkers.grammar import Grammar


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
