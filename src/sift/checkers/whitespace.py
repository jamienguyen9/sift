"""Whitespace problems: stray spaces, special-space indents and empty paragraphs."""

from __future__ import annotations

import re
from typing import Optional

from sift.checkers.base import WS, Checker, RegexChecker, register
from sift.clean.issues import Finding, Op
from sift.common.constants import OBJECTS, SPECIAL_CLASS, V_BREAK
from sift.common.textutil import ZERO_WIDTH_RX, span_back
from sift.epub.book import Paragraph
from sift.epub.xmlutil import has_id, has_nested_blocks, local, special_context

VISIBLE_SPACE = re.compile("[\u00a0\u2000-\u200a\u202f\u205f\u3000]")


EDGE_WS = "\\s\u200b\u200c\u200d\u2060\ufeff\u034f"  # zero-width too: "end. \u200c" ends in a space


def _has_space(run: str) -> bool:
    """True if run holds real whitespace (only zero-width characters: the zero-width check's job)."""
    return any(c.isspace() for c in run)


def _ws_finding(para: Paragraph, s: int, e: int, house_style: bool) -> Optional[Finding]:
    """Finding for whitespace at text[s:e], labelled by what kind it is."""
    ws = para.text[s:e]
    if VISIBLE_SPACE.search(ws):
        if house_style:
            return Finding(
                s,
                e,
                "",
                "special-space indent (book-wide style: removing changes the layout)",
                "This book indents most paragraphs with special spaces; check its CSS first.",
                default=False,
            )
        if special_context(para.block):
            return Finding(
                s,
                e,
                "",
                "special-space indent in verse / letter / centred text",
                "Probably deliberate layout",
                default=False,
            )
        return Finding(s, e, "", "special-space indent (NBSP / em space, visible)", "Visible stray indent")
    if "\n" in ws or "\r" in ws:
        return Finding(
            s,
            e,
            "",
            "source-formatting whitespace (invisible when rendered)",
            "Harmless cleanup of pretty-printed XHTML",
            default=False,
        )
    return Finding(s, e, "", "literal spaces / tabs", "Stray spaces")


@register
class QuoteSpacing(Checker):
    """'thing. "' -> 'thing."' and '" Hi' -> '"Hi': a space just inside the quote marks that open
    or close the paragraph (whitespace around them, like '<p> " Hi', is allowed)."""

    id, section, title = "quote_space", WS, "Space just inside quotation marks"
    OPEN = re.compile("^\\s*[\"“‘']([ \u00a0]+)(?=\\S)")
    CLOSE = re.compile("(?<=\\S)([ \u00a0]+)[\"”’']\\s*$")

    def check(self, para):
        text, keep = para.visible
        taken = -1
        for rx, key in ((self.OPEN, "space after the opening quote"), (self.CLOSE, "space before the closing quote")):
            m = rx.search(text)
            if m and m.start(1) > taken:  # '" "': one space, one fix
                taken = m.end(1)
                s, e = span_back(keep, m.start(1), m.end(1), len(para.text))
                yield Finding(s, e, "", key, self.title)


@register
class LeadingWhitespace(Checker):
    """Spaces at the start of a paragraph."""

    id, section, title = "leading_ws", WS, "Whitespace at paragraph start"
    RX = re.compile(f"^[{EDGE_WS}]+")

    def prepare(self, book, cfg):
        paras = [p for p in book.paragraphs() if local(p.block.tag) == "p" and p.text.strip()]
        indented = sum(1 for p in paras if VISIBLE_SPACE.search((self.RX.match(p.text) or [""])[0]))
        self.house_style = len(paras) >= 10 and indented / len(paras) >= 0.3

    def check(self, para):
        m = self.RX.match(para.text)
        if not m:
            return
        end = next((k for k in range(m.end()) if k in para.virtual), m.end())  # stop at <br>
        if 0 < end < len(para.text) and _has_space(para.text[:end]):
            f = _ws_finding(para, 0, end, self.house_style)
            if f:
                yield f


@register
class TrailingWhitespace(Checker):
    """Spaces at the end of a paragraph."""

    id, section, title = "trailing_ws", WS, "Whitespace at paragraph end"
    RX = re.compile(f"[{EDGE_WS}]+$")

    def check(self, para):
        m = self.RX.search(para.text)
        if not m:
            return
        start = max([k + 1 for k in range(m.start(), m.end()) if k in para.virtual], default=m.start())
        if 0 < start < m.end() and _has_space(para.text[start : m.end()]):
            f = _ws_finding(para, start, m.end(), False)
            if f:
                yield f


@register
class MultipleSpaces(RegexChecker):
    """Two or more spaces between words."""

    id, section, title = "multi_space", WS, "Multiple consecutive spaces"
    # Spaces before punctuation are handled by SpaceBeforePunct instead.
    rx = re.compile("(?<=\\S)[ \u00a0\u2000-\u200a]{2,}(?=[^\\s,;:!?.\u2026)\\]}\u201d\u2019])")

    def fix(self, m, para):
        run = m.group()
        if " " not in run:
            return " ", "run of non-breaking/typographic spaces", False
        if special_context(para.block):
            return " ", "multiple spaces in verse / letter (may be deliberate)", False
        prev = m.string[m.start() - 1]
        return " ", "double space after sentence" if prev in ".!?”\"'’" else "multiple spaces between words"


@register
class NbspMisuse(RegexChecker):
    """A non-breaking space between two ordinary words."""

    id, section, title = "nbsp", WS, "Non-breaking space between ordinary words"
    rx = re.compile("(?<=[a-z,;])\u00a0(?=[a-z])")

    def fix(self, m, para):
        if special_context(para.block):
            return None
        return " ", "NBSP between lowercase words"


@register
class EmptyParagraph(Checker):
    """Empty <p> elements (may be scene breaks, so unselected)."""

    id, section, title, default_selected = "empty_p", WS, "Empty paragraph", False

    def check(self, para):
        if local(para.block.tag) != "p" or ZERO_WIDTH_RX.sub("", para.text).strip(" \t\r\n\u00a0"):
            return
        if any(local(x.tag) in OBJECTS | {"svg", "hr", "math"} for x in para.block.iter()):
            return
        if has_nested_blocks(para.block):
            return  # '<p><div>text</div></p>': the text is a paragraph of its own
        if has_id(para.block):
            yield Finding(
                0,
                0,
                None,
                "empty paragraph that is a link target (kept)",
                "Has an id that a link or the TOC may point to; not removable.",
                op=Op.NOTE,
            )
            return
        cls = para.block.get("class") or ""
        if SPECIAL_CLASS.search(cls) or "\u00a0" in para.text:
            kind = "spacer paragraph (likely a scene break)"
        elif V_BREAK in para.text:
            kind = "paragraph containing only <br/>"
        else:
            kind = "empty <p>"
        yield Finding(
            0,
            len(para.text),
            None,
            kind,
            "Remove empty paragraph (may be a deliberate blank line!)",
            op=Op.REMOVE_BLOCK,
        )
