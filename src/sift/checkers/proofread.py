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
        self.found, self.problems = {}, []
        if cfg.fixes is None:
            return
        if cfg.fix_matches is None:  # both checkers share one pass over the book
            cfg.fix_matches = resolve(book, cfg.fixes)
        self.found, problems = cfg.fix_matches
        self.problems = list(problems) if self.sure else []  # one checker reports them

    def check(self, para):
        for entry, finding in self.found.get((para.doc.href, para.index), ()):
            if entry.sure == self.sure and not para.meta:
                yield finding

    def overlapped(self, para, finding):
        """Note an entry that gave way to a stronger ticked fix."""
        for entry, f in self.found[(para.doc.href, para.index)]:
            if f is finding:
                self.problems.append(f"line {entry.line}: overlapped by another fix")

    def finish(self, cfg):
        if self.problems:
            reasons = "; ".join(self.problems[:SHOWN_PROBLEMS])
            cfg.warnings.append(f"{len(self.problems)} fix list entries not used: {reasons}")


@register
class ProofreadUnsure(Proofread):
    """The entries not marked sure: listed, never ticked, never in the way of a ticked fix."""

    id = "proofread_unsure"
    priority = 0
    default_selected = False
    sure = False
