"""Run every checker over the book and group the results for the report and the UI."""

from __future__ import annotations

import bisect
import itertools
from collections import defaultdict
from typing import Callable, Iterator

from sift.checkers import all_checkers
from sift.checkers.base import SECTION_ORDER, Checker
from sift.checkers.rules import UserRules
from sift.clean.issues import TEXT_OPS, Finding, Issue, IssueGroup, Op
from sift.common.config import Config
from sift.epub.book import EpubBook, Paragraph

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
            first = len(issues)
            for c, f in found:
                if (
                    strong
                    and f.op in (*TEXT_OPS, Op.REMOVE_BLOCK, Op.STRIP_INVISIBLE)
                    and any(
                        p > c.priority
                        and f.start <= e
                        and s < max(f.end, f.start + 1)
                        # "strip invisible" and "remove paragraph" only give way to removing the paragraph:
                        # a fix inside it ('l'm' -> 'I'm' in a repeated title) must not block them
                        and (f.op not in (Op.STRIP_INVISIBLE, Op.REMOVE_BLOCK) or op == Op.REMOVE_BLOCK)
                        for p, s, e, op in strong.near(f.start, max(f.end, f.start + 1))
                    )
                ):
                    continue  # e.g. a 'misspelling' inside a watermark
                if f.op in TEXT_OPS and (f.replacement or "")[-1:].isspace() and (f.end, len(para.text)) in tail_cuts:
                    continue  # a space added before junk that is cut to the end would be left dangling
                d = c.default_selected if f.default is None else f.default
                issues.append(Issue(next(ids), c, para, f, para.text[f.start : f.end], d))
            if rules and len(issues) > first:
                try:
                    issues[first:] = _rules_after_fixes(rules, para, issues[first:], ids)
                except Exception as e:
                    cfg.warnings.append(f"{rules.id}: error in {doc.href} ¶{para.index + 1}: {e!r}")
        tick()
    for k, i in enumerate(issues):  # saved scans restore your picks by position
        i.id = k
    return issues


def _rules_after_fixes(rules: UserRules, para: Paragraph, here: list[Issue], ids: Iterator[int]) -> list[Issue]:
    """Also run your rules on the text as the ticked fixes will leave it ('...' is '\u2026' by then).
    A rule that matches changed text includes those fixes: apply uses the rule instead while it is picked."""
    fixes = sorted(
        (i for i in here if i.default and i.f.op == Op.REPLACE and i.f.replacement is not None and i.checker != rules),
        key=lambda i: (i.f.start, i.f.end),
    )
    pieces, changed, pos, size = [], [], 0, 0  # changed: (start, end) here and (start, end) in the fixed text
    for i in fixes:
        if i.f.start < pos:
            continue
        rep, at = i.f.replacement or "", size + i.f.start - pos
        pieces += [para.text[pos : i.f.start], rep]
        changed.append((i.f.start, i.f.end, at, at + len(rep)))
        pos, size = i.f.end, at + len(rep)
    if not changed:
        return here
    view = "".join(pieces) + para.text[pos:]
    starts, ends = [x[2] for x in changed], [x[3] for x in changed]
    grown = [0, *itertools.accumulate((d - c) - (b - a) for a, b, c, d in changed)]
    moved = {v + grown[bisect.bisect_right(changed, v, key=lambda x: x[1])] for v in para.virtual}
    edits = (*TEXT_OPS, Op.REMOVE_BLOCK)  # other fixes apply alongside a rule's edit
    spans = Spans([(k, i.f.start, max(i.f.end, i.f.start + 1), i.f.op) for k, i in enumerate(here) if i.f.op in edits])
    used: set[int] = set()  # fixes a rule already includes
    added: list[Issue] = []
    for f in list(rules.check_text(para, view, moved)):
        first, last = bisect.bisect_right(ends, f.start), bisect.bisect_left(starts, f.end)
        if first >= last or f.default is False:
            continue  # nothing changed here (found already), or unticked: keep the other fixes
        vs, ve = min(f.start, starts[first]), max(f.end, ends[last - 1])
        start = changed[first][0] - (starts[first] - vs)
        end = changed[last - 1][1] + (ve - ends[last - 1])
        if f.op == Op.REPLACE:
            rep = view[vs : f.start] + (f.replacement or "") + view[f.end : ve]
            f = f._replace(start=start, end=end, replacement=rep)
            if para.touches_virtual(start, end):
                continue
        else:  # the whole paragraph goes, or a note that it can't
            f = f._replace(start=0, end=len(para.text))
        taken = {k for k, s, e, _ in spans.near(f.start, f.end) if s < f.end and f.start < e}
        if taken & used or any(
            here[k].checker.priority >= rules.priority or (here[k].f.op != Op.REPLACE and here[k].default)
            for k in taken
        ):
            continue
        covers: tuple[Issue, ...] = ()
        if f.op == Op.REPLACE:
            used |= taken
            covers = tuple(here[k] for k in sorted(taken) if here[k].f.op == Op.REPLACE)
        added.append(Issue(next(ids), rules, para, f, para.text[f.start : f.end], True, covers=covers))
    return here + added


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
