"""Chapter headings and contents labels: read by the title checks, and by apply.py,
which keeps contents labels matching their chapter titles after fixes."""

from __future__ import annotations

import posixpath
import re
from typing import Optional

from sift.common.textutil import DASHES, squash
from sift.epub.book import ContentDoc, EpubBook, Paragraph
from sift.epub.prune import resolve
from sift.epub.split import chapter_number
from sift.epub.xmlutil import local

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


def one_separator(m: re.Match) -> str:
    """'Chapter 12 - : ' -> 'Chapter 12 - ' and 'Chapter 12: - ' -> 'Chapter 12: ' (keep the first one)."""
    sep = m.group(2).strip()
    return m.group(1) + (sep if sep == ":" else " " + sep) + " "


def clean_heading(text: str) -> str:
    """A chapter title without scraper notes, doubled separators or extra spaces."""
    return NOTE_RX.sub("", DOUBLE_SEP_RX.sub(one_separator, squash(text))).strip()


def chapter_heading(doc: ContentDoc) -> Optional[Paragraph]:
    """The chapter's title heading: a plain heading among its first few paragraphs."""
    return next((p for p in doc.paragraphs[:5] if is_heading(p) and not p.virtual), None)


def label_link(p: Paragraph) -> Optional[str]:
    """The chapter a label points to: <navPoint><navLabel><text> -> <content src>, or <a href>."""
    if local(p.block.tag) == "a":
        return p.block.get("href")
    point = p.block.getparent().getparent() if p.block.getparent() is not None else None
    content = point.find("{*}content") if point is not None else None
    return content.get("src") if content is not None else None


def label_target(book: EpubBook, label: Paragraph, by_href: Optional[dict] = None) -> Optional[Paragraph]:
    """The heading of the chapter a contents label points to (by_href: docs by path, if built)."""
    href = label_link(label)
    target = resolve(posixpath.dirname(label.doc.href), href) if href else None
    doc = (by_href or {d.href: d for d in book.docs}).get(target)
    return chapter_heading(doc) if doc is not None else None


def is_heading(para: Paragraph) -> bool:
    return not para.meta and para.doc.in_spine and local(para.block.tag) in HEADINGS
