"""Your proofreading fix list (--fixes) as checkers: sure entries ticked, the rest listed unticked."""

from __future__ import annotations

from sift.checkers.base import PROOF, Checker, register
from sift.clean.fixlist import resolve

SHOWN_PROBLEMS = 5


@register
class Proofread(Checker):
    """The list's sure entries; also reports the entries that could not be used."""

    id, section, title = "proofread", PROOF, "Proofreading fix"
    priority = 44  # over built-in fixes on the same text, under your rules
    sure = True

    def prepare(self, book, cfg):
        self.found = {}
        if cfg.fixes is None:
            return
        if cfg.fix_matches is None:  # both checkers share one pass over the book
            cfg.fix_matches = resolve(book, cfg.fixes)
        self.found, problems = cfg.fix_matches
        if problems and self.sure:
            reasons = "; ".join(problems[:SHOWN_PROBLEMS])
            cfg.warnings.append(f"{len(problems)} fix list entries not used: {reasons}")

    def check(self, para):
        for entry, finding in self.found.get((para.doc.href, para.index), ()):
            if entry.sure == self.sure and not para.meta:
                yield finding


@register
class ProofreadUnsure(Proofread):
    """The entries not marked sure: listed, never ticked, never in the way of a ticked fix."""

    id = "proofread_unsure"
    priority = 0
    default_selected = False
    sure = False
