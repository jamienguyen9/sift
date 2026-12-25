"""Your proofreading fix list (--fixes) as checkers: sure entries ticked, the rest listed unticked."""

from __future__ import annotations

from sift.checkers.base import PROOF, Checker, register
from sift.clean.fixlist import resolve
from sift.clean.issues import Op
from sift.common.textutil import plural

SHOWN_PROBLEMS = 5


@register
class Proofread(Checker):
    """The list's sure entries; also reports the entries not used and the sure ones left to do by hand."""

    id, section, title = "proofread", PROOF, "Proofreading fix"
    priority = 44  # over built-in fixes on the same text, under your rules
    sure = True

    def prepare(self, book, cfg):
        self.found, self.problems, self.by_hand = {}, [], []
        if cfg.fixes is None:
            return
        if cfg.fix_matches is None:  # both checkers share one pass over the book
            cfg.fix_matches = resolve(book, cfg.fixes)
        self.found, problems = cfg.fix_matches
        if self.sure:  # one checker reports them
            self.problems = list(problems)
            self.by_hand = [
                f"line {entry.line}: {f.message.removeprefix('Proofreading: ')}"
                for hits in self.found.values()
                for entry, f in hits
                if entry.sure and f.op == Op.NOTE
            ]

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
        for lines, what in ((self.problems, "not used"), (self.by_hand, "left to do by hand")):
            if lines:
                count = plural(len(lines), "fix list entry", "fix list entries")
                cfg.warnings.append(f"{count} {what}: {'; '.join(lines[:SHOWN_PROBLEMS])}")


@register
class ProofreadUnsure(Proofread):
    """The entries not marked sure: listed, never ticked, never in the way of a ticked fix."""

    id = "proofread_unsure"
    priority = 0
    default_selected = False
    sure = False
