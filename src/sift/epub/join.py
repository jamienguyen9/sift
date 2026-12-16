"""Join several parts of one story into one book: the reverse of split. Later parts keep their own files
under 'part2/', 'part3/'... so their links and styles work unchanged; only the package is built anew."""

from __future__ import annotations

import copy
import hashlib
import posixpath
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional
from urllib.parse import quote
from xml.sax.saxutils import escape, quoteattr

from lxml import etree

from sift.common.filenames import book_stem, shown_name
from sift.common.textutil import squash
from sift.epub.book import EpubBook
from sift.epub.metadata import OPF, cover_item, read_metadata
from sift.epub.prune import remove_documents, resolve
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


# Building the joined book


def part_path(k: int, zip_path: str, base_opf_dir: str) -> str:
    """Where a file of part k goes: its whole ZIP tree moves under 'part{k}/', so relative links still work."""
    return posixpath.join(base_opf_dir, f"part{k}", zip_path)


def _href(path: str, base_dir: str) -> str:
    """A manifest href for a ZIP path, relative to the package folder."""
    return quote(posixpath.relpath(path, base_dir or "."), safe="/")


def _cover_page_bytes(image_href: str, title: str, epub3: bool) -> bytes:
    doctype = "<!DOCTYPE html>\n" if epub3 else ""
    return (
        f'<?xml version="1.0" encoding="utf-8"?>\n{doctype}<html xmlns="http://www.w3.org/1999/xhtml">'
        f"<head><title>{escape(title)}</title></head><body><div>"
        f"<img src={quoteattr(image_href)} alt={quoteattr(title)}/></div></body></html>"
    ).encode()


def _left_out(part: JoinPart) -> set[str]:
    """The files of this part's chapters that were left out as repeats."""
    kept = {id(c) for c in part.keep}
    return {h for c in part.contents.chapters if id(c) not in kept for h in c.hrefs}


def _add_part(book: EpubBook, part: JoinPart, k: int) -> tuple[set[str], Optional[str]]:
    """Copy part k's files under part{k}/ and add its manifest items and reading order.
    Returns (its files to leave out, the page that shows its cover)."""
    src, base_dir = part.book, posixpath.dirname(book.opf_path)
    src_dir = posixpath.dirname(src.opf_path)
    root = book.opf_doc().tree.getroot()
    manifest, spine = root.find(f"{OPF}manifest"), root.find(f"{OPF}spine")
    epub3 = book.epub_version.startswith("3")
    package = {src.opf_path, *src.toc_docs}  # its own package, toc.ncx and nav are rebuilt, never copied
    for name, data in src.data.items():
        if name != "mimetype" and not name.startswith("META-INF/") and name not in package:
            book.set_entry(part_path(k, name, base_dir), data)
    src_root = src.opf_doc().tree.getroot()
    ids: dict[str, str] = {}
    for it in src_root.iter(f"{OPF}item"):
        path = resolve(src_dir, it.get("href", ""))
        if path is None or path in package:
            continue
        new = copy.deepcopy(it)
        ids[it.get("id", "")] = new_id = f"p{k}-{it.get('id', '')}"
        new.set("id", new_id)
        new.set("href", _href(part_path(k, path, base_dir), base_dir))
        for ref in ("fallback", "media-overlay"):
            if new.get(ref):
                new.set(ref, f"p{k}-{new.get(ref)}")
        props = [p for p in (new.get("properties") or "").split() if p not in ("cover-image", "nav")]
        if props and epub3:
            new.set("properties", " ".join(props))
        elif "properties" in new.attrib:
            del new.attrib["properties"]
        manifest.append(new)
    cover = part_path(k, part.cover_page, base_dir) if part.cover_page else None
    first_chapter = part.keep[0].hrefs[0] if part.keep else None
    for ref in src_root.iter(f"{OPF}itemref"):
        if ref.get("idref") not in ids:
            continue
        item = next(i for i in src_root.iter(f"{OPF}item") if i.get("id") == ref.get("idref"))
        if cover is None and part.cover_image and resolve(src_dir, item.get("href", "")) == first_chapter:
            cover = part_path(k, posixpath.join(src_dir, "sift-cover.xhtml"), base_dir)
            image = posixpath.relpath(part_path(k, part.cover_image, base_dir), posixpath.dirname(cover))
            book.set_entry(cover, _cover_page_bytes(image, part.title, epub3))
            etree.SubElement(
                manifest,
                f"{OPF}item",
                id=f"p{k}-sift-cover",
                href=_href(cover, base_dir),
                attrib={"media-type": "application/xhtml+xml"},
            )
            etree.SubElement(spine, f"{OPF}itemref", idref=f"p{k}-sift-cover")
        new_ref = copy.deepcopy(ref)
        new_ref.set("idref", ids[ref.get("idref")])
        new_ref.attrib.pop("id", None)
        spine.append(new_ref)
    front = {h for h in part.contents.front if h != part.cover_page and h not in package}
    return {part_path(k, h, base_dir) for h in front | _left_out(part)}, cover


def build_joined(plan: JoinPlan) -> EpubBook:
    """One book from the planned parts: a copy of part 1 with each later part under part{k}/."""
    book = plan.parts[0].book.clone()
    left_out = _left_out(plan.parts[0])
    for k, part in enumerate(plan.parts[1:], 2):
        files, _ = _add_part(book, part, k)
        left_out |= files
    book.opf_doc().dirty = True
    book.refresh_package()
    remove_documents(book, left_out)
    return book
