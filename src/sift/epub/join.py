"""Join several parts of one story into one book: the reverse of split. Later parts keep their own files
under 'part2/', 'part3/'... so their links and styles work unchanged; only the package is built anew."""

from __future__ import annotations

import copy
import hashlib
import posixpath
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional
from urllib.parse import quote
from xml.sax.saxutils import escape, quoteattr

from lxml import etree

from sift.common.filenames import book_stem, shown_name
from sift.common.textutil import squash
from sift.epub.book import EpubBook, xml_parser
from sift.epub.metadata import OPF, apply_metadata, cover_item, read_metadata, with_changes
from sift.epub.obfuscation import ENC_NS, font_keys, obfuscated_fonts, rekey_fonts
from sift.epub.prune import (
    EPUB_TYPE,
    NCX_TYPE,
    ncx_docs,
    remove_documents,
    renumber_play_order,
    resolve,
    set_ncx_uid,
)
from sift.epub.split import Chapter, Contents, new_identifier, read_contents

NCX_NS = "http://www.daisy.org/z3986/2005/ncx/"
CONTAINER_NS = "urn:oasis:names:tc:opendocument:xmlns:container"
ENCRYPTION = "META-INF/encryption.xml"
XHTML_NS = "http://www.w3.org/1999/xhtml"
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
    try:
        parts = [_open(p) for p in paths]
    except (etree.XMLSyntaxError, KeyError) as e:
        raise JoinError(f"A part's files could not be read: {e}") from e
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
    for part in parts[1:]:
        if not part.keep:
            name = shown_name(part.path)
            warnings.append(f"{name} has nothing new (every chapter is in an earlier part), so it is left out.")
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
    items = {i.get("id"): i for i in src_root.iter(f"{OPF}item")}
    for ref in src_root.iter(f"{OPF}itemref"):
        if ref.get("idref") not in ids:
            continue
        item = items[ref.get("idref")]
        if cover is None and part.cover_image and resolve(src_dir, item.get("href", "")) == first_chapter:
            cover = part_path(k, posixpath.join(src_dir, "sift-cover.xhtml"), base_dir)
            image = quote(
                posixpath.relpath(part_path(k, part.cover_image, base_dir), posixpath.dirname(cover)), safe="/"
            )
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


Entry = tuple[str, str, list]  # a contents entry: label, ZIP path (with #fragment), child entries


def _target(base: str, href: str) -> Optional[str]:
    path = resolve(base, href)
    frag = href.split("#", 1)[1] if "#" in href else ""
    return path + (f"#{frag}" if frag else "") if path else None


def _ncx_entries(book: EpubBook, path: str) -> list[Entry]:
    base = posixpath.dirname(path)

    def read(point: etree._Element) -> list[Entry]:
        """The entry, or its children when it links nowhere."""
        label, c = point.find("{*}navLabel"), point.find("{*}content")
        target = _target(base, c.get("src", "")) if c is not None else None
        kids = [e for p in point.findall("{*}navPoint") for e in read(p)]
        return [(squash("".join(label.itertext())) if label is not None else "", target, kids)] if target else kids

    navmap = book.get_doc(path).tree.getroot().find("{*}navMap")
    return [e for p in navmap.findall("{*}navPoint") for e in read(p)] if navmap is not None else []


def _toc_list(book: EpubBook, path: str) -> Optional[etree._Element]:
    """The <ol> of a nav page's table of contents."""
    for nav in book.get_doc(path).tree.getroot().iter("{*}nav"):
        if "toc" in (nav.get(EPUB_TYPE) or "").split():
            return nav.find("{*}ol")
    return None


def _nav_entries(book: EpubBook, path: str) -> list[Entry]:
    base = posixpath.dirname(path)

    def read(li: etree._Element) -> list[Entry]:
        """The entry, or its children when it is a heading without a link."""
        a, sub = li.find("{*}a"), li.find("{*}ol")
        target = _target(base, a.get("href", "")) if a is not None else None
        kids = [e for i in sub.findall("{*}li") for e in read(i)] if sub is not None else []
        return [(squash("".join(a.itertext())), target, kids)] if a is not None and target else kids

    ol = _toc_list(book, path)
    return [e for i in ol.findall("{*}li") for e in read(i)] if ol is not None else []


def _relative(target: str, page: str) -> str:
    path, _, frag = target.partition("#")
    return quote(posixpath.relpath(path, posixpath.dirname(page) or "."), safe="/") + (f"#{frag}" if frag else "")


def merge_contents(book: EpubBook, part: JoinPart, k: int, cover_href: Optional[str]) -> None:
    """Add part k's contents entries (moved under part{k}/) to the joined toc.ncx and nav page,
    led by an entry named after the part that opens at its cover."""
    src, base_dir = part.book, posixpath.dirname(book.opf_path)
    ncx = [h for h in src.toc_docs if src.media_types.get(h) == NCX_TYPE]
    try:
        found = _ncx_entries(src, ncx[0]) if ncx else _nav_entries(src, src.nav_href) if src.nav_href else []
    except etree.XMLSyntaxError:
        found = []  # unreadable contents: its chapters are still in the reading order

    gone = set(part.contents.front) | _left_out(part)  # its cover too: it gets the titled entry below

    def moved(entries: list[Entry]) -> list[Entry]:
        """Move entries under part{k}/; one for a page left out gives way to its children."""
        out: list[Entry] = []
        for label, target, kids in entries:
            if target.partition("#")[0] in gone:
                out.extend(moved(kids))
            else:
                out.append((label, part_path(k, target, base_dir), moved(kids)))
        return out

    entries = moved(found)
    if cover_href:
        entries.insert(0, (part.title, cover_href, []))
    for path in ncx_docs(book)[:1]:
        doc = book.get_doc(path)
        navmap = doc.tree.getroot().find("{*}navMap")
        if navmap is None:
            continue
        orders = [
            int(o) for o in (e.get("playOrder") for e in doc.tree.getroot().iter("{*}navPoint")) if (o or "").isdigit()
        ]
        count = iter(range(max(orders, default=0) + 1, 10**9))

        def point(parent: etree._Element, e: Entry) -> None:
            n = next(count)
            el = etree.SubElement(parent, f"{{{NCX_NS}}}navPoint", id=f"p{k}-n{n}", playOrder=str(n))
            etree.SubElement(etree.SubElement(el, f"{{{NCX_NS}}}navLabel"), f"{{{NCX_NS}}}text").text = e[0]
            etree.SubElement(el, f"{{{NCX_NS}}}content", src=_relative(e[1], path))
            for c in e[2]:
                point(el, c)

        for e in entries:
            point(navmap, e)
        renumber_play_order(doc)
    if book.nav_href:
        ol = _toc_list(book, book.nav_href)
        if ol is not None:

            def item(parent: etree._Element, e: Entry) -> None:
                li = etree.SubElement(parent, f"{{{XHTML_NS}}}li")
                etree.SubElement(li, f"{{{XHTML_NS}}}a", href=_relative(e[1], book.nav_href or "")).text = e[0]
                if e[2]:
                    sub = etree.SubElement(li, f"{{{XHTML_NS}}}ol")
                    for c in e[2]:
                        item(sub, c)

            for e in entries:
                item(ol, e)
            book.get_doc(book.nav_href).dirty = True


Placed = list[tuple[int, JoinPart]]  # the later parts that add something, with their part{k} numbers


def _free_numbers(book: EpubBook, n: int) -> list[int]:
    """n part numbers part 1 doesn't use yet: a book joined before already holds part2/ and p2- ids."""
    base_dir = posixpath.dirname(book.opf_path)
    folder = re.compile(re.escape(posixpath.join(base_dir, "part")) + r"(\d+)/")
    used = [int(m[1]) for name in book.data if (m := folder.match(name))]
    used += [
        int(m[1])
        for i in book.opf_doc().tree.getroot().iter(f"{OPF}item")
        if (m := re.match(r"p(\d+)-", i.get("id", "")))
    ]
    start = max(used, default=1) + 1
    return list(range(start, start + n))


def _merge_encryption(book: EpubBook, placed: Placed) -> None:
    """List every part's obfuscated fonts, at their new paths, in the joined META-INF/encryption.xml."""
    base_dir = posixpath.dirname(book.opf_path)
    added = []
    for k, part in placed:
        raw = part.book.data.get(ENCRYPTION)
        if not raw or not obfuscated_fonts(part.book):
            continue
        for ed in etree.fromstring(raw, xml_parser()).iter(f"{{{ENC_NS}}}EncryptedData"):
            ref = ed.find(f".//{{{ENC_NS}}}CipherReference")
            if ref is not None and ref.get("URI", "") in obfuscated_fonts(part.book):
                ref.set("URI", part_path(k, ref.get("URI", ""), base_dir))
                added.append(ed)
    if not added:
        return
    raw = book.data.get(ENCRYPTION)
    root = etree.fromstring(raw, xml_parser()) if raw else etree.Element(f"{{{CONTAINER_NS}}}encryption")
    root.extend(added)
    book.set_entry(ENCRYPTION, etree.tostring(root, encoding="utf-8", xml_declaration=True))


def _identity(book: EpubBook, first: JoinPart, placed: Placed) -> None:
    """A new id for the joined book (the same each time these parts are joined), fonts re-keyed to it."""
    base_dir = posixpath.dirname(book.opf_path)
    old = [(font_keys(p.book), set(obfuscated_fonts(p.book))) for _, p in placed]
    others = "+".join(read_metadata(p.book).identifier for _, p in placed)
    first_keys, first_fonts = font_keys(first.book), set(obfuscated_fonts(first.book))
    set_ncx_uid(book, new_identifier(book, f"#joined-{others}"))
    new = font_keys(book)
    rekey_fonts(book, first_keys, new, only=first_fonts)
    for (k, _), (keys, fonts) in zip(placed, old):
        rekey_fonts(book, keys, new, only={part_path(k, f, base_dir) for f in fonts})


def build_joined(plan: JoinPlan, title: Optional[str] = None) -> EpubBook:
    """One book from the planned parts: a copy of part 1 with each later part under part{k}/,
    its own id, and the given title (else the plan's)."""
    try:
        return _build(plan, title)
    except (etree.XMLSyntaxError, KeyError) as e:
        raise JoinError(f"A part's files could not be read: {e}") from e


def _build(plan: JoinPlan, title: Optional[str]) -> EpubBook:
    book = plan.parts[0].book.clone()
    later = [p for p in plan.parts[1:] if p.keep]  # a part with nothing new adds nothing, not even its cover
    placed = list(zip(_free_numbers(book, len(later)), later))
    left_out = _left_out(plan.parts[0])
    for k, part in placed:
        files, cover = _add_part(book, part, k)
        merge_contents(book, part, k, cover)
        left_out |= files
    book.opf_doc().dirty = True
    book.refresh_package()
    remove_documents(book, left_out)
    _merge_encryption(book, placed)
    _identity(book, plan.parts[0], placed)
    meta = read_metadata(book)
    name = title or plan.title
    series = "" if name == meta.series else meta.series  # joined volumes are the whole series now
    apply_metadata(book, with_changes(meta, {"title": name, "series": series, "series_index": ""}))
    return book
