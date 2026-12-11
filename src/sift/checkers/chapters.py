"""Titles and chapters: scraper junk in the book title and author, messy chapter headings,
table-of-contents labels that don't match their chapter, duplicate and missing chapters."""

from __future__ import annotations

import hashlib
import posixpath
import re
from typing import Optional

from sift.checkers.base import TITLES, Checker, register
from sift.clean.issues import Finding, Op
from sift.common.constants import V_BREAK, V_OBJECT
from sift.common.textutil import DASHES, EM_DASH, EN_DASH, span_back, squash
from sift.epub.book import Paragraph
from sift.epub.metadata import clean_title, is_placeholder_author
from sift.epub.prune import resolve
from sift.epub.split import chapter_number, read_contents
from sift.epub.xmlutil import local, removable

HEADINGS = {"h1", "h2", "h3", "h4", "h5", "h6"}

# Notes left in chapter titles: "[Correct title]", "(Edited)"
NOTE_RX = re.compile(
    r"(?i)\s*[\[(](?:correct(?:ed)?\s+title|title\s+correct(?:ed|ion)?|edited|unedited|fixed|revised|"
    r"re-?upload(?:ed)?|updated|raw|mtl|machine\s+translat(?:ed|ion)|teaser|draft)[\])]"
)
# "Chapter 2255 - : Painful Sale", "Chapter 2257: - Salt Water Liver"
SEP = "[" + DASHES + ":]"
DOUBLE_SEP_RX = re.compile(
    r"(?i)^(\s*(?:(?:chapter|chap|ch\.?|episode)\s*)?\d+)(\s*" + SEP + r")(?:\s*" + SEP + r")+\s*"
)
WORDS_RX = re.compile(r"\w+")
PREFIX_RX = re.compile(r"(?i)^\s*(?:(?:chapter|chap|ch|episode|ep)\.?\s*)?\d+\s*")


def heading_key(text: str) -> tuple[Optional[int], str]:
    """What a heading says, ignoring format: 'Chapter 12 - Dawn!' and '12: dawn' both give (12, 'dawn')."""
    t = NOTE_RX.sub("", squash(text)).casefold()
    number = chapter_number(t)
    if number is not None:
        t = PREFIX_RX.sub("", t, count=1)
    return number, " ".join(WORDS_RX.findall(t))


def _one_separator(m: re.Match) -> str:
    """'Chapter 12 - : ' -> 'Chapter 12 - ' and 'Chapter 12: - ' -> 'Chapter 12: ' (keep the first one)."""
    sep = m.group(2).strip()
    return m.group(1) + (sep if sep == ":" else " " + sep) + " "


def clean_heading(text: str) -> str:
    """A chapter title without scraper notes, doubled separators or extra spaces."""
    return NOTE_RX.sub("", DOUBLE_SEP_RX.sub(_one_separator, squash(text))).strip()


def chapter_heading(doc) -> Optional[Paragraph]:
    """The chapter's title heading: a plain heading among its first few paragraphs."""
    return next((p for p in doc.paragraphs[:5] if _is_heading(p) and not p.virtual), None)


def label_target(book, label: Paragraph, by_href: Optional[dict] = None) -> Optional[Paragraph]:
    """The heading of the chapter a contents label points to (by_href: docs by path, if built)."""
    href = TocLabel._link(label)
    target = resolve(posixpath.dirname(label.doc.href), href) if href else None
    doc = (by_href or {d.href: d for d in book.docs}).get(target)
    return chapter_heading(doc) if doc is not None else None


def _is_heading(para: Paragraph) -> bool:
    return not para.meta and para.doc.in_spine and local(para.block.tag) in HEADINGS


def _first_body(para: Paragraph) -> bool:
    """True for the first body paragraph of a chapter (where chapter-wide findings are shown)."""
    return not para.meta and para.doc.in_spine and next(p for p in para.doc.paragraphs if not p.meta) is para


@register
class ScraperTitle(Checker):
    """'Shadow Slave Novel Chapters | Light Novel World' -> 'Shadow Slave' (package and toc.ncx)."""

    id, section, title = "scraper_title", TITLES, "Website name in book title"
    meta_ok = True

    def check(self, para):
        if para.role != "title":
            return
        cleaned = clean_title(para.text)
        if cleaned != para.text.strip():
            yield Finding(
                0,
                len(para.text),
                cleaned,
                f"{para.text.strip()} → {cleaned}",
                f"{para.doc.label}: book title “{para.text.strip()}” → “{cleaned}”",
            )


@register
class PlaceholderAuthor(Checker):
    """An author of '<unknown>' or a website name: remove it so readers show no author instead."""

    id, section, title = "placeholder_author", TITLES, "Placeholder author"
    meta_ok = True

    def check(self, para):
        if para.role == "author" and is_placeholder_author(para.text):
            text = para.text.strip()
            yield Finding(0, len(para.text), None, text, f"author “{text}” is not a real name", op=Op.REMOVE_META)


@register
class HeadingCleanup(Checker):
    """Scraper notes ('[Correct title]') and doubled separators ('12 - : Title') in chapter titles."""

    id, section, title = "heading_cleanup", TITLES, "Messy chapter title"
    meta_ok = True

    def check(self, para):
        on_label = para.meta and not para.doc.in_spine and not para.role  # table-of-contents label
        on_title = para.meta and para.doc.in_spine  # the page's <title>
        if not (_is_heading(para) or on_label or on_title) or len(para.text) > 300:
            return
        text, keep = para.visible  # 'Chapter\u200c 2291: - Title' too
        shown = text.strip()
        m = DOUBLE_SEP_RX.match(text)
        if m:
            s, e = span_back(keep, m.start(), m.end(), len(para.text))
            yield Finding(s, e, _one_separator(m), "doubled separator after chapter number", f"“{shown}”")
        for n in NOTE_RX.finditer(text):
            note = n.group(0).strip()
            s, e = span_back(keep, n.start(), n.end(), len(para.text))
            yield Finding(s, e, "", f"note {note}", f"scraper note {note} in “{shown}”")


@register
class RepeatedHeading(Checker):
    """A chapter title shown twice at the top of the chapter (often once as h1, once as h2)."""

    id, section, title = "repeated_heading", TITLES, "Repeated chapter title"

    def check(self, para):
        if para.meta or not para.doc.in_spine or not 1 <= para.index <= 4 or para.virtual:
            return
        if local(para.block.tag) not in HEADINGS | {"p"} or len(para.text) > 200:
            return
        first = next((p for p in para.doc.paragraphs[: para.index] if _is_heading(p)), None)
        if first is None:
            return
        key = heading_key(para.text)
        if key == heading_key(first.text) and (key[0] is not None or key[1]):
            op = Op.REMOVE_BLOCK if removable(para.block) else Op.NOTE
            msg = f"{para.doc.label}: “{squash(para.text)}” repeats the title “{squash(first.text)}”"
            yield Finding(0, len(para.text), None, "repeated chapter title", msg, op=op)


# 'Chapter 12' with nothing else: WebToEpub's heading, the real title on the line below it
BARE_RX = re.compile(r"(?i)^\s*(?:chapter|chap|ch\.?|episode|ep\.?)\s*(\d+)\s*[.:]?\s*$")
# That line: 'C12: Dawn', 'Chapter 12 - Side Story 1: Dawn', '12: Dawn' (a bare number needs a separator)
TITLE_LINE_RX = re.compile(
    r"(?i)^(?:(?:chapter|chap|ch|c|episode|ep)\.?\s*(\d+)\s*(?:[" + DASHES + r":.]\s*|\s+)"
    r"|(\d+)\s*[" + DASHES + r":.]\s*)(?=\S)"
)


def _all_bold(para: Paragraph) -> bool:
    """True if every word of the paragraph sits inside <b> or <strong> ('(2' bold, ')' not, is fine)."""
    bold = False
    for seg in para.segments:
        if seg.attr is None or not re.search(r"\w", para.text[seg.start : seg.end]):
            continue
        el = seg.el if seg.attr == "text" else seg.el.getparent()
        while el is not None and el is not para.block and local(el.tag) not in ("b", "strong"):
            el = el.getparent()
        if el is None or el is para.block:
            return False
        bold = True
    return bold


@register
class TitleLine(Checker):
    """'Chapter 12' as the heading and 'C12: Dawn' in bold under it: the heading becomes
    'Chapter 12: Dawn', so the Kobo's contents show real titles. The line under it goes."""

    id, section, title = "title_line", TITLES, "Chapter title under a bare heading"

    def check(self, para):
        if not _is_heading(para) or len(para.block) or para.virtual:
            return
        bare = BARE_RX.match(para.text)
        paras = para.doc.paragraphs
        if bare is None or para.index + 1 >= len(paras):
            return
        line = paras[para.index + 1]
        tag = local(line.block.tag)
        if line.meta or line.block is not para.block.getnext() or tag not in HEADINGS | {"p"}:
            return
        if V_OBJECT in line.text or V_BREAK in line.text.strip():
            return  # an image would go with the line; a <br> at its end ('Title<br/>') is fine
        text = squash(line.text)
        m = TITLE_LINE_RX.match(text)
        if not m or len(text) > 150 or (m.group(1) or m.group(2)) != bare.group(1) or not removable(line.block):
            return
        if tag == "p" and not _all_bold(line):
            return  # a story paragraph that starts with the number ('12: the count was wrong')
        heading = squash(para.text).rstrip(" .:")
        title = text if text.casefold().startswith(heading.casefold()) else f"{heading}: {text[m.end() :]}"
        msg = f"{para.doc.label}: “{heading}” becomes “{title}”; the line under it goes"
        yield Finding(0, len(para.text), title, "title moved into a bare “Chapter N” heading", msg, op=Op.RETITLE)


PLAIN_DASH = str.maketrans(EN_DASH + EM_DASH, "--")


@register
class TocLabel(Checker):
    """Make contents labels match their chapter titles ('1: Dawn' -> 'Chapter 1: Dawn').
    Only when both have the same number and words and differ just in format."""

    id, section, title = "toc_label", TITLES, "Contents label differs from chapter title"
    meta_ok = True
    priority = 26  # wins over other fixes on the label: the heading carries those (labels re-synced after)

    def prepare(self, book, cfg):
        headings = {}
        for d in book.docs:
            if d.in_spine:
                h = chapter_heading(d)
                if h is not None:
                    headings[d.href] = h
        self.targets: dict[int, Paragraph] = {}
        for d in book.docs:
            if d.in_spine or d.href not in book.toc_docs:
                continue
            base = posixpath.dirname(d.href)
            for p in d.paragraphs:
                href = self._link(p)
                target = resolve(base, href) if href else None
                if target in headings:
                    self.targets[id(p.block)] = headings[target]

    @staticmethod
    def _link(p: Paragraph) -> Optional[str]:
        """The chapter a label points to: <navPoint><navLabel><text> -> <content src>, or <a href>."""
        if local(p.block.tag) == "a":
            return p.block.get("href")
        point = p.block.getparent().getparent() if p.block.getparent() is not None else None
        content = point.find("{*}content") if point is not None else None
        return content.get("src") if content is not None else None

    def check(self, para):
        heading = self.targets.get(id(para.block)) if para.meta and not para.role else None
        if heading is None or para.virtual:
            return
        wanted = clean_heading(heading.text)
        if para.text.translate(PLAIN_DASH) == wanted:
            return  # the label's en or em dash reads better than the title's hyphen
        if para.text != wanted and heading_key(para.text) == heading_key(heading.text):
            yield Finding(
                0,
                len(para.text),
                wanted,
                "contents label → chapter title",
                f"“{para.text.strip()}” → “{wanted}”",
            )


@register
class DuplicateChapter(Checker):
    """A chapter whose text is an exact copy of an earlier one (a scraper fetched it twice)."""

    id, section, title = "duplicate_chapter", TITLES, "Duplicate chapter"
    MIN_CHARS = 500  # short pages ("Chapter coming soon") are not compared

    def prepare(self, book, cfg):
        seen: dict[bytes, str] = {}
        self.copies: dict[str, str] = {}
        for d in book.docs:
            if not d.in_spine:
                continue
            body = " ".join(p.squashed.casefold() for p in d.paragraphs if not p.meta and not _is_heading(p))
            if len(body) < self.MIN_CHARS:
                continue
            key = hashlib.blake2b(
                body.encode(), digest_size=16
            ).digest()  # not the text: saves a book's worth of memory
            if key in seen:
                self.copies[d.href] = seen[key]
            else:
                seen[key] = d.label

    def check(self, para):
        original = self.copies.get(para.doc.href)
        if original and _first_body(para):
            msg = f"{para.doc.label} has the same text as {original}; removing it also removes it from the contents"
            yield Finding(0, len(para.text), None, "duplicate chapter", msg, op=Op.REMOVE_DOC)


@register
class MissingChapters(Checker):
    """Gaps in chapter numbering (report only): 'Chapters 2260-2263 are missing'."""

    id, section, title = "missing_chapters", TITLES, "Missing chapters"
    default_selected = False

    def prepare(self, book, cfg):
        self.gaps: dict[str, str] = {}
        contents = read_contents(book)
        if not contents.numbered:
            return
        for a, b in zip(contents.chapters, contents.chapters[1:]):
            if b.number > a.number + 1:
                missing = f"{a.number + 1}" if b.number == a.number + 2 else f"{a.number + 1}-{b.number - 1}"
                count = b.number - a.number - 1
                self.gaps[b.hrefs[0]] = f"Chapter(s) {missing} missing ({count}) between {a.number} and {b.number}"

    def check(self, para):
        gap = self.gaps.get(para.doc.href)
        if gap and _first_body(para):
            yield Finding(0, 0, None, "gap in chapter numbers", gap + ". Check the source or re-download.", op=Op.NOTE)
