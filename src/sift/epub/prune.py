"""Remove whole chapters from a book and tidy everything that pointed at them.
Used by splitting into volumes and by removing duplicate chapters."""

from __future__ import annotations

import posixpath
import re
from typing import Optional
from urllib.parse import unquote

from lxml import etree

from sift.epub.book import ContentDoc, EpubBook
from sift.epub.metadata import DC, OPF, cover_item
from sift.epub.xmlutil import local

LINK_RX = re.compile(rb"""<(?:\w+:)?a\b[^>]*?\shref\s*=\s*["']([^"']*)""")
NCX_SRC_RX = re.compile(rb"""<(?:\w+:)?content\b[^>]*?\ssrc\s*=\s*["']([^"']*)""")
REF_RX = re.compile(rb"""(?:src|href|url)\s*[=(]\s*["']?([^"')\s>]+)""")
EPUB_TYPE = "{http://www.idpf.org/2007/ops}type"
NCX_TYPE = "application/x-dtbncx+xml"


def resolve(base: str, href: str) -> Optional[str]:
    """Relative link -> path inside the ZIP (None for web links and in-page anchors)."""
    target = unquote(href.split("#")[0].strip())
    if not target or re.match(r"^[a-z][a-z0-9+.-]*:", target, re.I):
        return None
    return posixpath.normpath(posixpath.join(base, target))


def _drop_links(doc: ContentDoc, removed: set[str]) -> None:
    """Fix links to removed chapters: a list item holding only such a link is deleted,
    any other link becomes plain text."""
    base = posixpath.dirname(doc.href)
    root = doc.tree.getroot()

    def gone(a: etree._Element) -> bool:
        target = resolve(base, a.get("href", ""))
        return target is not None and target in removed

    for a in list(root.iter("{*}a")):
        if a.getroottree().getroot() is not root or not gone(a):
            continue  # already removed with its list item, or a link we keep
        doc.dirty = True
        li = a.getparent()
        if li is not None and local(li.tag) == "li":
            others = [x for x in li.iter("{*}a") if x is not a and x.get("href") and not gone(x)]
            if not others:
                _remove_list_item(li)
                continue
        ns = etree.QName(a).namespace
        a.tag = f"{{{ns}}}span" if ns else "span"
        for attr in list(a.attrib):
            if attr not in ("id", "class"):
                del a.attrib[attr]


def _links_to(raw: bytes, path: str, removed: set[str]) -> bool:
    """Quick check (no parsing): does this page link to a removed chapter?"""
    base = posixpath.dirname(path)
    return any(resolve(base, m.group(1).decode("utf-8", "replace")) in removed for m in LINK_RX.finditer(raw))


def _remove_list_item(li: etree._Element) -> None:
    """Remove li; remove its list too if that leaves it empty (and a non-toc nav left empty)."""
    lst = li.getparent()
    if lst is None:
        return
    lst.remove(li)
    if any(local(c.tag) == "li" for c in lst):
        return
    holder = lst.getparent()
    if holder is None:
        return
    if local(holder.tag) == "li":
        holder.remove(lst)
    elif local(holder.tag) == "nav" and "toc" not in (holder.get(EPUB_TYPE) or "").split():
        if holder.getparent() is not None:
            holder.getparent().remove(holder)
    elif local(holder.tag) != "nav":
        holder.remove(lst)


def _fix_ncx(doc: ContentDoc, removed: set[str]) -> None:
    """Drop entries for removed chapters and renumber playOrder."""
    root = doc.tree.getroot()
    base = posixpath.dirname(doc.href)

    def target(el: etree._Element) -> Optional[str]:
        c = el.find("{*}content")
        return resolve(base, c.get("src", "")) if c is not None else None

    for nav in list(root.iter("{*}navPoint", "{*}pageTarget")):
        if nav.getroottree().getroot() is not root or target(nav) not in removed:
            continue
        kept = next((d for d in nav.iter("{*}navPoint") if d is not nav and target(d) not in removed), None)
        if kept is None:
            nav.getparent().remove(nav)
        else:  # a part heading whose own page is gone: point it at its first remaining child
            nav.find("{*}content").set("src", kept.find("{*}content").get("src"))
    renumber_play_order(doc)


def renumber_play_order(doc: ContentDoc) -> None:
    """Number toc.ncx entries 1, 2, 3... in their current order (a page target shares its page's number)."""
    points = [
        e for e in doc.tree.getroot().iter("{*}navPoint", "{*}pageTarget") if (e.get("playOrder") or "").isdigit()
    ]
    new_order = {v: str(k) for k, v in enumerate(sorted({int(e.get("playOrder")) for e in points}), 1)}
    for e in points:
        e.set("playOrder", new_order[int(e.get("playOrder"))])
    doc.dirty = True


def _drop_unused_images(book: EpubBook, manifest: etree._Element, opf_dir: str) -> None:
    """Remove images that only the removed chapters used (the cover always stays)."""
    cover = cover_item(book)
    refs: set[str] = set()
    for it in manifest.findall(f"{OPF}item"):
        mt = it.get("media-type", "")
        if mt.startswith("image/") and mt != "image/svg+xml":
            continue
        path = resolve(opf_dir, it.get("href", ""))
        for m in REF_RX.finditer(book.data.get(path, b"") if path else b""):
            refs.add(posixpath.basename(unquote(m.group(1).decode("utf-8", "replace")).split("#")[0]))
    unused = set()
    for it in list(manifest.findall(f"{OPF}item")):
        mt = it.get("media-type", "")
        if not mt.startswith("image/") or it is cover:
            continue
        path = resolve(opf_dir, it.get("href", ""))
        if path and posixpath.basename(path) not in refs:
            manifest.remove(it)
            unused.add(path)
    book.remove_entries(unused)


def ncx_docs(book: EpubBook) -> list[str]:
    """Paths of the book's toc.ncx files."""
    return [path for path, mt in _pages(book) if mt == NCX_TYPE]


def set_ncx_uid(book: EpubBook, uid: str) -> None:
    """toc.ncx repeats the book id in <meta name="dtb:uid">; keep it in step."""
    for path in ncx_docs(book):
        try:
            doc = book.get_doc(path)
        except etree.XMLSyntaxError:
            continue
        for m in doc.tree.getroot().iter("{*}meta"):
            if m.get("name") == "dtb:uid":
                m.set("content", uid)
                doc.dirty = True


def remove_documents(book: EpubBook, removed: set[str]) -> None:
    """Delete these files (paths inside the ZIP) and everything pointing at them: spine,
    manifest, guide, contents, links. Then drop images nothing uses any more."""
    if not removed:
        return
    opf = book.opf_doc()
    root = opf.tree.getroot()
    opf_dir = posixpath.dirname(book.opf_path)
    manifest = root.find(f"{OPF}manifest")
    gone_ids = set()
    for it in list(manifest.findall(f"{OPF}item")):
        if resolve(opf_dir, it.get("href", "")) in removed:
            gone_ids.add(it.get("id"))
            manifest.remove(it)
    spine = root.find(f"{OPF}spine")
    for ref in list(spine.findall(f"{OPF}itemref")) if spine is not None else []:
        if ref.get("idref") in gone_ids:
            spine.remove(ref)
    guide = root.find(f"{OPF}guide")
    if guide is not None:
        for ref in list(guide.findall(f"{OPF}reference")):
            if resolve(opf_dir, ref.get("href", "")) in removed:
                guide.remove(ref)
        if not len(guide):  # an empty <guide> is invalid
            root.remove(guide)
    md = root.find(f"{OPF}metadata")
    for src in list(md.findall(f"{DC}source")) if md is not None else []:
        if src.get("id", "").removeprefix("id.") in gone_ids:  # WebToEpub's per-chapter source links
            md.remove(src)
    book.remove_entries(removed)
    book.spine = [h for h in book.spine if h not in removed]
    opf.dirty = True
    unlink(book, removed)
    _drop_unused_images(book, manifest, opf_dir)


def _pages(book: EpubBook) -> list[tuple[str, str]]:
    """(path, media type) of every manifest item that is in the ZIP."""
    root = book.opf_doc().tree.getroot()
    opf_dir = posixpath.dirname(book.opf_path)
    items = ((resolve(opf_dir, it.get("href", "")), it.get("media-type", "")) for it in root.iter(f"{OPF}item"))
    return [(path, mt) for path, mt in items if path in book.data]


def unlink(book: EpubBook, removed: set[str]) -> None:
    """Drop contents entries (nav, toc.ncx) and links that point at these paths."""
    dirty = book.dirty_docs()  # pages edited in memory (a joined nav page) are checked as they now are
    for path, mt in _pages(book):
        if mt == NCX_TYPE:
            fix = lambda doc: _fix_ncx(doc, removed)  # noqa: E731
        elif mt == "application/xhtml+xml" and _links_to(book.entry_bytes(path, dirty), path, removed):
            fix = lambda doc: _drop_links(doc, removed)  # noqa: E731
        else:
            continue
        try:
            fix(book.get_doc(path))
        except etree.XMLSyntaxError:
            pass  # a broken page is copied as it is


def missing_targets(book: EpubBook) -> dict[str, str]:
    """Book files that contents entries or links point at but the ZIP lacks: {target: page}."""
    missing: dict[str, str] = {}
    dirty = book.dirty_docs()  # pages already edited (a removed chapter's entries are gone there)
    for path, mt in _pages(book):
        rx = NCX_SRC_RX if mt == NCX_TYPE else LINK_RX if mt == "application/xhtml+xml" else None
        if rx is None:
            continue
        base = posixpath.dirname(path)
        for m in rx.finditer(book.entry_bytes(path, dirty)):
            target = resolve(base, m.group(1).decode("utf-8", "replace"))
            if target and target not in book.data:
                missing.setdefault(target, path)
    return missing
