"""Join several parts of one story into one book: the reverse of split. Later parts keep their own files
under 'part2/', 'part3/'... so their links and styles work unchanged; only the package is built anew."""

from __future__ import annotations

import hashlib
import posixpath
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from lxml import etree

from sift.common.filenames import book_stem, shown_name
from sift.common.textutil import squash
from sift.epub.book import EpubBook
from sift.epub.metadata import cover_item, read_metadata
from sift.epub.prune import resolve
from sift.epub.split import Chapter, Contents, read_contents

MIN_CHARS = 500  # like duplicate_chapter: short pages ('Chapter coming soon') are never called repeats
BODY_TEXT = (
    "//*[local-name()='body']//text()[not(ancestor::*[local-name()='h1' or local-name()='h2' or "
    "local-name()='h3' or local-name()='h4' or local-name()='h5' or local-name()='h6'])]"
)


class JoinError(ValueError):
    """Parts that can't be joined, with a message for the user."""


@dataclass
class JoinPart:
    """One input book and what it gives the joined book."""

    path: Path
    book: EpubBook
    contents: Contents
    cover_page: Optional[str]  # a front-matter page showing the cover (None: the cover is only an image)
    cover_image: Optional[str]  # the cover image inside the ZIP
    keep: list[Chapter] = field(default_factory=list)  # its chapters minus repeats of earlier ones
    title: str = ""
    authors: list[str] = field(default_factory=list)


@dataclass
class JoinPlan:
    """The parts in reading order, what was left out and what the reader should know."""

    parts: list[JoinPart]
    repeats: list[str]  # labels of chapters left out as exact repeats
    warnings: list[str]
    title: str  # proposed title of the joined book


def chapter_key(book: EpubBook, hrefs: list[str]) -> Optional[bytes]:
    """A fingerprint of a chapter's text without its headings (None if too short to compare)."""
    texts = []
    for href in hrefs:
        try:
            root = book.get_doc(href).tree.getroot()
        except (etree.XMLSyntaxError, KeyError):
            return None
        texts.extend(root.xpath(BODY_TEXT))
    body = squash(" ".join(texts)).casefold()
    if len(body) < MIN_CHARS:
        return None
    return hashlib.blake2b(body.encode(), digest_size=16).digest()


def _cover_page(book: EpubBook, front: list[str], image: Optional[str]) -> Optional[str]:
    """The front-matter page that shows the cover image (or is named like a cover)."""
    name = posixpath.basename(image).encode() if image else None
    for href in front:
        if href == book.nav_href:
            continue
        if (name and name in book.data.get(href, b"")) or "cover" in posixpath.basename(href).lower():
            return href
    return None


def _open(path: Path) -> JoinPart:
    book = EpubBook(path)
    contents = read_contents(book)
    meta = read_metadata(book)
    item = cover_item(book)
    image = resolve(posixpath.dirname(book.opf_path), item.get("href", "")) if item is not None else None
    part = JoinPart(path, book, contents, _cover_page(book, contents.front, image), image)
    part.title, part.authors = meta.title or book_stem(path.name), meta.authors
    return part


def _span(a: int, b: int) -> str:
    return f"Chapter {a} is" if a == b else f"Chapters {a}-{b} are"


def plan_join(paths: list[Path]) -> JoinPlan:
    """Open the parts and work out their order, the repeats to leave out and the warnings."""
    if len(paths) < 2:
        raise JoinError("Joining needs at least two books.")
    parts = [_open(p) for p in paths]
    warnings: list[str] = []
    if all(p.contents.numbered and p.contents.chapters for p in parts):
        parts.sort(key=lambda p: p.contents.chapters[0].number)  # stable: equal starts keep the given order
    else:
        warnings.append("Some parts have no chapter numbers, so they are joined in the order given.")
    seen: dict[bytes, str] = {}
    numbered: dict[int, tuple[Optional[bytes], str]] = {}
    repeats: list[str] = []
    for part in parts:
        name = shown_name(part.path)
        for ch in part.contents.chapters:
            key = chapter_key(part.book, ch.hrefs)
            if key is not None and key in seen:
                repeats.append(ch.label)
                continue
            if part.contents.numbered and ch.number in numbered and numbered[ch.number][1] != name:
                other = numbered[ch.number][1]
                warnings.append(f"Chapter {ch.number} is in {other} and {name} with different text; both kept.")
            if key is not None:
                seen[key] = ch.label
            numbered.setdefault(ch.number, (key, name))
            part.keep.append(ch)
    if all(p.contents.numbered for p in parts):
        for prev, nxt in zip(parts, parts[1:]):
            if prev.keep and nxt.keep and nxt.keep[0].number > prev.keep[-1].number + 1:
                a, b = prev.keep[-1].number + 1, nxt.keep[0].number - 1
                warnings.append(f"{_span(a, b)} missing between {shown_name(prev.path)} and {shown_name(nxt.path)}.")
    if len({tuple(sorted(a.casefold() for a in p.authors)) for p in parts}) > 1:
        warnings.append("The parts have different authors; check they are one story.")
    series = {read_metadata(p.book).series for p in parts}
    title = series.pop() if len(series) == 1 and "" not in series else parts[0].title
    return JoinPlan(parts, repeats, warnings, title)
