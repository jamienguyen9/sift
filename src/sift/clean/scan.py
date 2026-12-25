"""Run every checker over the book and group the results for the report and the UI."""

from __future__ import annotations

import bisect
import itertools
from collections import defaultdict
from typing import Callable, Iterator, Optional

from sift.checkers import all_checkers
from sift.checkers.base import SECTION_ORDER, Checker
from sift.checkers.proofread import Proofread
from sift.checkers.rules import UserRules
from sift.clean.issues import TEXT_OPS, Finding, Issue, IssueGroup, Op
from sift.clean.rulefix import preview
from sift.common.config import Config
from sift.epub.book import EpubBook

OPS = frozenset(Op)
WINDOW = 64  # longer high-priority spans (whole-paragraph removals) are few and checked one by one


class Spans:
    """A paragraph's high-priority spans (priority, start, end, op), looked up by position.
    Checking every finding against all of them was far too slow on one-paragraph chapters."""

    def __init__(self, spans: list[tuple[int, int, int, str]]) -> None:
        self.short = sorted((x for x in spans if x[2] - x[1] <= WINDOW), key=lambda x: x[1])
        self.starts = [x[1] for x in self.short]
        self.long = [x for x in spans if x[2] - x[1] > WINDOW]

    def near(self, start: int, end: int) -> Iterator[tuple[int, int, int, str]]:
        """Spans that may overlap [start, end). Can include a few that don't: callers check for themselves."""
        yield from self.short[bisect.bisect_left(self.starts, start - WINDOW) : bisect.bisect_left(self.starts, end)]
        yield from self.long


def overlaps(spans: Spans, c: Checker, f: Finding) -> bool:
    """True if a span from a higher-priority checker takes f's place."""
    return f.op in (*TEXT_OPS, Op.REMOVE_BLOCK, Op.STRIP_INVISIBLE) and any(
        p > c.priority
        and f.start <= e
        and s < max(f.end, f.start + 1)
        # "strip invisible" and "remove paragraph" only give way to removing the paragraph:
        # a fix inside it ('l'm' -> 'I'm' in a repeated title) must not block them
        and (f.op not in (Op.STRIP_INVISIBLE, Op.REMOVE_BLOCK) or op == Op.REMOVE_BLOCK)
        for p, s, e, op in spans.near(f.start, max(f.end, f.start + 1))
    )


def ticked(c: Checker, f: Finding) -> bool:
    """True if the finding starts out ticked."""
    return c.default_selected if f.default is None else f.default


def ticked_spans(found: list[tuple[Checker, Finding]], above: int) -> Spans:
    """The spans of fixes above this priority that will be ticked."""
    return Spans(
        [
            (c.priority, f.start, f.end, f.op)
            for c, f in found
            if c.priority > above
            and (f.op == Op.REMOVE_BLOCK or f.op in TEXT_OPS and f.end > f.start and f.replacement is not None)
            and ticked(c, f)
        ]
    )


def scan(book: EpubBook, cfg: Config, tick: Callable[[], None] = lambda: None) -> list[Issue]:
    """Run all checkers on every paragraph and return the Issues."""
    checkers = [c() for c in all_checkers() if c.languages is None or cfg.base_lang in c.languages]
    for c in checkers:
        try:
            c.prepare(book, cfg)
        except Exception as e:  # one broken checker must not kill the scan
            c.enabled = False
            cfg.warnings.append(f"{c.id}: disabled after error in prepare(): {e!r}")
    ids = itertools.count()
    issues: list[Issue] = []
    active = [c for c in checkers if c.enabled]
    rules = next((c for c in active if isinstance(c, UserRules) and c.rules), None)
    for doc in book.docs:
        for para in doc.paragraphs:
            found: list[tuple[Checker, Finding]] = []
            for c in (c for c in active if c.meta_ok or not para.meta):
                try:
                    for f in c.check(para):
                        if f.op not in OPS:
                            raise ValueError(f"unknown op {f.op!r}")  # reported below like any checker error
                        if f.op in TEXT_OPS:
                            if f.replacement is not None and para.text[f.start : f.end] == f.replacement:
                                continue
                            if para.touches_virtual(f.start, f.end):
                                continue  # would cross <br>/nested block/image
                        found.append((c, f))
                except Exception as e:
                    cfg.warnings.append(f"{c.id}: error in {doc.href} ¶{para.index + 1}: {e!r}")
            spans = [
                (c.priority, f.start, f.end, f.op)
                for c, f in found
                if c.priority and (f.op in TEXT_OPS and f.end > f.start or f.op == Op.REMOVE_BLOCK)
            ]
            strong = Spans(spans) if spans else None  # most paragraphs have none
            tail_cuts = {(f.start, f.end) for c, f in found if c.priority and f.op in TEXT_OPS and f.replacement == ""}
            joins = [(c, f) for c, f in found if f.op == Op.MERGE_NEXT]
            if len(joins) > 1:  # one join, offered once: the strongest, then ticked, then your list's
                keep = max(joins, key=lambda j: (j[0].priority, ticked(*j), isinstance(j[0], Proofread)))
                found = [(c, f) for c, f in found if f.op != Op.MERGE_NEXT or f is keep[1]]
            first = len(issues)
            winners: Optional[Spans] = None  # worked out only for a paragraph with a sure fix list entry
            for c, f in found:
                if isinstance(c, Proofread):  # your fix list: unsure entries stay, sure ones give way to ticks
                    if c.sure:
                        winners = winners or ticked_spans(found, c.priority)
                        if overlaps(winners, c, f):
                            c.overlapped(para, f)
                            continue
                elif strong and overlaps(strong, c, f):
                    continue  # e.g. a 'misspelling' inside a watermark
                elif f.op in TEXT_OPS and (f.replacement or "")[-1:].isspace() and (f.end, len(para.text)) in tail_cuts:
                    continue  # a space added before junk that is cut to the end would be left dangling
                d = ticked(c, f)
                issues.append(Issue(next(ids), c, para, f, para.text[f.start : f.end], d))
            if rules and len(issues) > first:
                try:
                    issues += preview(rules, para, issues[first:], ids)
                except Exception as e:
                    cfg.warnings.append(f"{rules.id}: error in {doc.href} ¶{para.index + 1}: {e!r}")
        tick()
    for c in active:
        c.finish(cfg)
    return issues


def group_issues(issues: list[Issue]) -> dict[str, list[IssueGroup]]:
    """Group issues by (checker, key) and sort them into report sections."""
    groups: dict[tuple[str, str], IssueGroup] = {}
    for i in issues:
        groups.setdefault((i.checker.id, i.f.group), IssueGroup(i.checker, i.f.group, [])).issues.append(i)
    sections: dict[str, list[IssueGroup]] = defaultdict(list)
    # Groups with ticked fixes first, then suggestions, biggest first: '1,412x invisible
    # source whitespace' must not push the real fixes off the screen.
    ticked = {k: any(i.ticked for i in g.issues) for k, g in groups.items()}
    for k, g in sorted(groups.items(), key=lambda kg: (not ticked[kg[0]], -len(kg[1].issues))):
        sections[g.checker.section].append(g)
    order = {s: k for k, s in enumerate(SECTION_ORDER)}
    return dict(sorted(sections.items(), key=lambda kv: order.get(kv[0], len(order))))
