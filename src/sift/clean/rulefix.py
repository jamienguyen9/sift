"""Your rules on the text as other fixes leave it ('...' is '\\u2026' by then). The scan uses this to
list such matches; apply runs it again on the fixes you actually picked."""

from __future__ import annotations

import bisect
import itertools
from typing import TYPE_CHECKING, Iterator, Optional, cast

from sift.clean.issues import TEXT_OPS, Finding, Issue, Op
from sift.clean.rules import matches
from sift.epub.book import Paragraph

if TYPE_CHECKING:
    from sift.checkers.rules import UserRules

RULE_ID = "user_rule"


class Taken:
    """Ranges already spoken for, kept sorted so a paragraph full of matches stays quick."""

    def __init__(self) -> None:
        self.spans: list[tuple[int, int]] = []

    def overlaps(self, start: int, end: int) -> bool:
        k = bisect.bisect_left(self.spans, (max(end, start + 1), -1))
        return k > 0 and max(self.spans[k - 1][1], self.spans[k - 1][0] + 1) > start

    def add(self, start: int, end: int) -> None:
        if not self.overlaps(start, end):
            bisect.insort(self.spans, (start, end))


def on_fixed_text(
    rules: UserRules, para: Paragraph, picked: list[Issue], only: Optional[set[str]] = None
) -> Iterator[tuple[Finding, list[Issue]]]:
    """Each rule match on the text the picked fixes would leave, as (finding in the paragraph's own
    offsets, the fixes its replacement includes). Ticked matches never overlap each other.
    only: the rules picked (apply). Without it (scan) an unticked match is listed but holds no place."""
    fixes, taken = [], Taken()
    for i in sorted(picked, key=lambda i: (i.f.start, i.f.end)):
        if i.f.op == Op.REPLACE and i.replacement is not None and (i.checker.id != RULE_ID):
            fixes.append(i)
        elif i.f.op in TEXT_OPS and (i.checker.id != RULE_ID or i.custom is not None):
            taken.add(i.f.start, i.f.end)  # a rule keeps off these
    pieces, changed, pos, size = [], [], 0, 0  # changed: (start, end) here, (start, end) in the view, fix
    for i in fixes:
        if i.f.start < pos:
            continue
        rep, at = i.replacement or "", size + i.f.start - pos
        pieces += [para.text[pos : i.f.start], rep]
        changed.append((i.f.start, i.f.end, at, at + len(rep), i))
        pos, size = i.f.end, at + len(rep)
    if not changed:
        return
    view = "".join(pieces) + para.text[pos:]
    starts, ends = [x[2] for x in changed], [x[3] for x in changed]
    grown = [0, *itertools.accumulate((d - c) - (b - a) for a, b, c, d, _ in changed)]
    moved = {v + grown[bisect.bisect_right(changed, v, key=lambda x: x[1])] for v in para.virtual}
    used: set[int] = set()  # indexes into changed
    for f in rules.check_text(para, view, moved):
        if only is not None and f.group not in only:
            continue
        near = range(bisect.bisect_left(ends, f.start), bisect.bisect_right(starts, f.end))
        hit = [
            k
            for k in near
            # a cut right at the edge of a match counts: 'early$' only matches once the ad is gone
            if starts[k] < f.end
            and f.start < ends[k]
            or starts[k] == ends[k]
            and f.start <= starts[k] <= f.end
            and k not in used
        ]
        if f.op != Op.REPLACE:  # the whole paragraph goes, or a note that it can't
            yield f._replace(start=0, end=len(para.text)), [changed[k][4] for k in hit]
            continue
        if hit:
            a, _, c, _, _ = changed[hit[0]]
            _, b, _, d, _ = changed[hit[-1]]
            vs, ve = min(f.start, c), max(f.end, d)
            start, end = a - (c - vs), b + (ve - d)
        else:
            shift = grown[bisect.bisect_right(ends, f.start)]
            vs, ve, start, end = f.start, f.end, f.start - shift, f.end - shift
        if any(k in used for k in hit) or taken.overlaps(start, end) or para.touches_virtual(start, end):
            continue
        if only is not None or f.default is not False:
            taken.add(start, end)
            used.update(hit)
        rep = view[vs : f.start] + (f.replacement or "") + view[f.end : ve]
        yield f._replace(start=start, end=end, replacement=rep), [changed[k][4] for k in hit]


def preview(rules: UserRules, para: Paragraph, here: list[Issue], ids: Iterator[int]) -> list[Issue]:
    """Issues for matches that only appear once the ticked fixes are in."""
    listed: dict[str, Taken] = {}
    for i in here:
        if i.checker is rules:
            listed.setdefault(i.f.group, Taken()).add(i.f.start, i.f.end)
    found = [
        f
        for f, included in on_fixed_text(rules, para, [i for i in here if i.ticked])
        if included and not (f.group in listed and listed[f.group].overlaps(f.start, f.end))  # not on the text as is
    ]
    return [  # ids are taken last: saved scans rely on them having no gaps
        Issue(next(ids), rules, para, f, para.text[f.start : f.end], f.default is not False) for f in found
    ]


def _typed_first(para: Paragraph, items: list[Issue], skipped: list[str]) -> tuple[list[Issue], dict[int, list[Issue]]]:
    """A rule match you typed over wins: the fixes inside it are part of what you typed."""
    typed = sorted((i for i in items if i.checker.id == RULE_ID and i.custom is not None), key=lambda i: i.f.start)
    if not typed:
        return items, {}
    ends = [i.f.end for i in typed]
    carried: dict[int, list[Issue]] = {id(i): [i] for i in typed}
    rest = []
    for i in items:
        if id(i) in carried:
            rest.append(i)
            continue
        k = bisect.bisect_right(ends, i.f.start)
        if k == len(typed) or typed[k].f.start >= max(i.f.end, i.f.start + 1):
            rest.append(i)
        elif typed[k].f.start <= i.f.start and i.f.end <= typed[k].f.end:
            carried[id(typed[k])].append(i)
        else:
            skipped.append(f"{para.doc.href} ¶{para.index + 1}: overlapping edit skipped ({i.f.group})")
    return rest, carried


def resolve(para: Paragraph, items: list[Issue], skipped: list[str]) -> tuple[list[Issue], dict[int, list[Issue]]]:
    """A paragraph's picked text edits, with your rules run on what the other picked fixes leave.
    Returns (edits to make, {id(edit): the picked issues that edit carries out})."""
    mine = [i for i in items if i.checker.id == RULE_ID and i.custom is None]
    if not mine:
        return _typed_first(para, items, skipped)
    rules = cast("UserRules", mine[0].checker)
    by_rule: dict[str, list[Issue]] = {}
    for i in sorted(mine, key=lambda i: i.f.start):
        by_rule.setdefault(i.f.group, []).append(i)
    ends = {name: [i.f.end for i in found] for name, found in by_rule.items()}  # one rule's matches don't overlap
    done: set[int] = set()  # id() of the issues a combined edit carries out
    edits: list[Issue] = []
    carried: dict[int, list[Issue]] = {}
    combined = Taken()
    for f, included in on_fixed_text(rules, para, items, set(by_rule)):
        if not included or f.op != Op.REPLACE:
            continue
        chosen = []
        for k in range(bisect.bisect_right(ends[f.group], f.start), len(ends[f.group])):
            i = by_rule[f.group][k]
            if i.f.start >= f.end:
                break
            if id(i) not in done:
                chosen.append(i)
        if not chosen:
            continue
        edit = Issue(chosen[0].id, rules, para, f, para.text[f.start : f.end], True)
        edits.append(edit)
        carried[id(edit)] = [*chosen, *included]
        done.update(id(i) for i in carried[id(edit)])
        combined.add(f.start, f.end)
    source: dict[str, set[tuple[int, int]]] = {}
    for i in items:
        if id(i) in done:
            continue
        if i.checker.id == RULE_ID and i.custom is None:
            name = i.f.group
            if name not in source:  # once per rule: a paragraph may hold thousands of matches
                source[name] = {
                    m[:2] for r in rules.rules if r.name == name for m in matches(r, para.text, para.virtual)
                }
            if (i.f.start, i.f.end) not in source[name]:
                skipped.append(f"{para.doc.href} ¶{para.index + 1}: rule “{name}” no longer matches, skipped")
                continue
        if combined.overlaps(i.f.start, i.f.end):
            skipped.append(f"{para.doc.href} ¶{para.index + 1}: overlapping edit skipped ({i.f.group})")
            continue
        edits.append(i)
    edits, typed = _typed_first(para, edits, skipped)
    for key, inside in typed.items():
        carried[key] = [j for i in inside for j in carried.get(id(i), [i])]
    return edits, carried


def still_removes(issue: Issue, items: list[Issue]) -> bool:
    """True if a remove_paragraph rule still matches, as the text is or as the picked fixes leave it."""
    rules = cast("UserRules", issue.checker)
    named = [r for r in rules.rules if r.name == issue.f.group and r.remove_paragraph]
    if any(matches(r, issue.para.text, issue.para.virtual) for r in named):
        return True
    return any(f.op != Op.REPLACE for f, _ in on_fixed_text(rules, issue.para, items, {issue.f.group}))
