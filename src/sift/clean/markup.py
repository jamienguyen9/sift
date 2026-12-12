"""Optional page-structure repair, offered at the end: invalid tags, attributes and links."""

from __future__ import annotations

import posixpath
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Optional

from lxml import etree

from sift.common.constants import OPS_NS
from sift.common.textutil import plural
from sift.epub.book import ContentDoc, EpubBook
from sift.epub.htmlparse import XHTML_NS
from sift.epub.prune import missing_targets, ncx_docs, unlink
from sift.epub.xmlutil import local

HTML5_BLOCK = {
    "nav",
    "section",
    "article",
    "aside",
    "header",
    "footer",
    "main",
    "figure",
    "figcaption",
    "hgroup",
    "details",
    "summary",
}


HTML5_INLINE = {"mark", "time", "bdi", "data", "output", "meter", "progress"}


INLINE_ONLY = {
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "p",
    "span",
    "a",
    "em",
    "strong",
    "i",
    "b",
    "u",
    "small",
    "sub",
    "sup",
    "label",
    "cite",
    "q",
    "abbr",
    "dfn",
    "code",
    "var",
    "kbd",
    "samp",
    "big",
    "tt",
}


# Every element any HTML or XHTML version has; anything else in the XHTML namespace is a site's own
HTML_TAGS = set(
    "a abbr acronym address applet area article aside audio b base basefont bdi bdo big blink blockquote body "
    "br button canvas caption center cite code col colgroup data datalist dd del details dfn dialog dir div dl "
    "dt em embed fieldset figcaption figure font footer form frame frameset h1 h2 h3 h4 h5 h6 head header "
    "hgroup hr html i iframe img input ins kbd label legend li link main map mark marquee math menu meta meter "
    "nav nobr noframes noscript object ol optgroup option output p param picture pre progress q rb rp rt rtc "
    "ruby s samp script search section select slot small source span strike strong style sub summary sup svg "
    "table tbody td template textarea tfoot th thead time title tr track tt u ul var video wbr".split()
)


MOVABLE_BLOCKS = {"div", "p", "blockquote", "pre", "h1", "h2", "h3", "h4", "h5", "h6"} | HTML5_BLOCK


# Tags none of the tag checks can flag (not <p>: one inside a heading is).
PLAIN_TAGS = {"span", "em", "i", "b", "strong", "a", "br", "img", "body", "html", "head", "title", "meta", "link"}
SAFE_SCHEMES = {"http", "https", "mailto", "tel", "ftp"}


# Presentational tags no EPUB allows: (new tag, CSS). 's' and 'u' are fine in HTML5, not in XHTML 1.1.
OBSOLETE = {
    "strike": ("s", "text-decoration: line-through"),
    "center": ("div", "text-align: center"),
    "font": ("span", ""),
}
LEGACY_ONLY = {"s": ("span", "text-decoration: line-through"), "u": ("span", "text-decoration: underline")}


NOTE_MARKER_RX = re.compile(r"^\s*[\[(]?\s*(?:\d{1,3}|[*†‡]|note)\s*[\])]?\s*$", re.I)


@dataclass
class MarkupFix:
    """One page-structure problem (and its fix)."""

    doc: str
    kind: str
    detail: str
    el: Optional[etree._Element] = field(default=None, repr=False, compare=False)  # where it was found


def _letters(text: str) -> str:
    """Letters and digits only, lowercased (for comparing titles)."""
    return re.sub(r"[\W_]+", "", text).lower()


def _keep_tail_remove(el: etree._Element) -> None:
    """Remove el but keep the text that follows it."""
    parent, prev = el.getparent(), el.getprevious()
    if el.tail:
        if prev is not None:
            prev.tail = (prev.tail or "") + el.tail
        else:
            parent.text = (parent.text or "") + el.tail
    parent.remove(el)


def _unwrap(el: etree._Element) -> None:
    """Replace el by its content (text, children, tail all kept in place)."""
    parent, idx = el.getparent(), el.getparent().index(el)
    prev = el.getprevious()

    def add_before(text: str) -> None:
        if not text:
            return
        if prev is not None:
            prev.tail = (prev.tail or "") + text
        else:
            parent.text = (parent.text or "") + text

    add_before(el.text or "")
    children = list(el)
    for k, child in enumerate(children):
        parent.insert(idx + k, child)
    if children:
        children[-1].tail = (children[-1].tail or "") + (el.tail or "")
    else:
        add_before(el.tail or "")
    el.tail = None
    parent.remove(el)


def _book_nav(el: etree._Element) -> bool:
    """True for the book's own navs (contents, landmarks, page list)."""
    return bool(el.get(f"{{{OPS_NS}}}type") or (el.get("role") or "").startswith("doc-"))


def _add_style(el: etree._Element, css: str) -> None:
    style = (el.get("style") or "").strip().rstrip(";")
    el.set("style", f"{style}; {css}" if style else css)


def _rename(el: etree._Element, name: str) -> None:
    """Change an element's tag name, keeping its namespace."""
    ns = etree.QName(el).namespace
    el.tag = f"{{{ns}}}{name}" if ns else name


@dataclass
class _Page:
    """One chapter being checked: what the checks need to know, and the problems found so far."""

    doc: ContentDoc
    apply: bool
    legacy: bool  # XHTML 1.x rules: an EPUB 2 book, or a chapter with an XHTML 1 doctype
    headings: set[str]  # its headings, letters only (a nav bar repeating one was copied from the site)
    ids: dict[str, set[str]]  # every chapter's ids, by path (to repair links)
    fixes: list[MarkupFix] = field(default_factory=list)

    def add(self, el: etree._Element, kind: str, detail: str) -> None:
        self.fixes.append(MarkupFix(self.doc.href, kind, detail, el))


def repair_markup(book: EpubBook, apply: bool) -> list[MarkupFix]:
    """Find page-structure problems (and fix them if apply): copied nav bars, HTML5 tags in old
    XHTML, blocks inside headings or paragraphs, align="...", scraper attributes, and links
    into a browser extension."""
    found: list[MarkupFix] = []
    chapters = [d for d in book.docs if d.in_spine]
    ids = {d.href: {e.get("id") for e in d.tree.iter() if isinstance(e.tag, str) and e.get("id")} for d in chapters}
    epub3 = book.epub_version.startswith("3")
    for d in chapters:
        root = d.tree.getroot()
        headings = {
            _letters("".join(h.itertext()))
            for h in root.iter()
            if isinstance(h.tag, str) and local(h.tag) in {"h1", "h2", "h3", "h4", "h5", "h6", "title"}
        }
        headings.discard("")
        legacy = not epub3 or "XHTML 1" in (d.tree.docinfo.public_id or "")
        page = _Page(d, apply, legacy, headings, ids)
        for el in list(root.iter()):
            if not isinstance(el.tag, str) or (apply and el.getroottree().getroot() is not root):
                continue  # comment/PI, or removed along with an ancestor
            name, parent = local(el.tag), el.getparent()
            if name == "nav" and _copied_nav(page, el, name, parent):
                continue
            if name not in PLAIN_TAGS:  # cheap test first: skips most inline tags
                name = _old_tags(page, el, name)
                if _unknown_tag(page, el, name, parent):
                    continue
                _nested_block(page, el, name, parent)
            if el.attrib:
                _bad_attributes(page, el, name)
                if name == "a":
                    _foreign_link(page, el, name)
        if apply and page.fixes:
            d.dirty = True
        found.extend(page.fixes)
    found.extend(_ncx_ids(book, apply))
    missing = missing_targets(book)
    for target, page_href in sorted(missing.items()):
        found.append(
            MarkupFix(page_href, "contents entry or link to a missing file removed", posixpath.basename(target))
        )
    for href in book.html_chapters():
        found.append(MarkupFix(href, "HTML chapter written as XHTML", "what EPUB readers expect"))
    if apply:
        if missing:
            unlink(book, set(missing))
        book.use_xhtml()
    return found


def _copied_nav(page: _Page, el: etree._Element, name: str, parent: Optional[etree._Element]) -> bool:
    """A website nav bar copied into the chapter (the book's own navs have an epub:type). True if removed."""
    if name != "nav" or parent is None or _book_nav(el):
        return False
    words = _letters("".join(el.itertext()))
    if words and words not in page.headings and not any(words in h or h in words for h in page.headings):
        return False
    page.add(el, "website navigation bar removed", f'<nav class="{el.get("class", "")}"> repeating the chapter title')
    if page.apply:
        _keep_tail_remove(el)
    return True


def _old_tags(page: _Page, el: etree._Element, name: str) -> str:
    """HTML5-only tags in an XHTML 1.x chapter, and presentational ones (<strike>, <center>, <font>,
    <s> and <u> in XHTML 1.1). Returns the tag's name after the fix."""
    if page.legacy and (name in HTML5_BLOCK or name in HTML5_INLINE):
        new = "div" if name in HTML5_BLOCK else "span"
        page.add(el, "HTML5-only tag in an older-format chapter", f"<{name}> → <{new}>")
        if page.apply:
            _rename(el, new)
        name = new
    swap = OBSOLETE.get(name) or (LEGACY_ONLY.get(name) if page.legacy else None)
    if not swap:
        return name
    new, css = swap
    new = "span" if page.legacy and new == "s" else new
    color = el.get("color") if name == "font" else None
    css = f"color: {color}" if color else css
    page.add(el, "obsolete presentational tag", f"<{name}> → <{new}>")
    if page.apply:
        _rename(el, new)
        for a in ("color", "face", "size") if name == "font" else ():
            el.attrib.pop(a, None)
        if css:
            _add_style(el, css)
    return new


def _unknown_tag(page: _Page, el: etree._Element, name: str, parent: Optional[etree._Element]) -> bool:
    """A tag no HTML has (a site's own <subtxt> around its watermark): its text stays. True if unwrapped."""
    if name in HTML_TAGS or etree.QName(el).namespace not in (XHTML_NS, None) or parent is None:
        return False
    page.add(el, "tag that isn't HTML taken out (its text kept)", f"<{name}>")
    if page.apply:
        _unwrap(el)
    return True


def _nested_block(page: _Page, el: etree._Element, name: str, parent: Optional[etree._Element]) -> None:
    """A block inside a heading, paragraph or inline tag becomes a <span>."""
    if parent is not None and name in MOVABLE_BLOCKS and local(parent.tag) in INLINE_ONLY:
        page.add(el, "block nested inside a heading or paragraph", f"<{name}> inside <{local(parent.tag)}> → <span>")
        if page.apply:
            _rename(el, "span")


def _bad_attributes(page: _Page, el: etree._Element, name: str) -> None:
    """align="..." (becomes CSS), and in XHTML 1.x: role, aria-*, data-* and epub:type."""
    align = el.get("align")
    if align is not None:
        how = align.lower()
        if name == "img" and how in ("left", "right"):
            css = f"float: {how}"
        elif how in ("left", "right", "center", "justify"):
            css = f"text-align: {how}"
        else:
            css = ""
        page.add(el, "obsolete align attribute", f'align="{align}" → {css or "removed"}')
        if page.apply:
            del el.attrib["align"]
            if css:
                _add_style(el, css)
    if not page.legacy:
        return
    bad = [a for a in el.attrib if a == "role" or a.startswith(("aria-", "data-")) or a == f"{{{OPS_NS}}}type"]
    if bad:
        page.add(el, "attribute not allowed in this format", ", ".join(etree.QName(a).localname for a in bad))
        if page.apply:
            for a in bad:
                del el.attrib[a]


def _foreign_link(page: _Page, el: etree._Element, name: str) -> None:
    """A link into someone's browser or disk: pointed back into the book, or else taken out."""
    href = el.get("href") if name == "a" else None
    m = re.match(r"([a-z][\w+.-]*):", href or "", re.I)
    if not href or not m or m.group(1).lower() in SAFE_SCHEMES:
        return
    scheme, frag = m.group(1), href.split("#", 1)[1] if "#" in href else ""
    here = page.doc.href
    if frag in page.ids[here]:
        target: Optional[str] = f"#{frag}"
    else:
        elsewhere = (h for h, s in page.ids.items() if frag and frag in s)
        target = next((posixpath.relpath(h, posixpath.dirname(here)) + f"#{frag}" for h in elsewhere), None)
    text = "".join(el.itertext())
    if target:
        page.add(el, "broken link repaired", f"{scheme}:… → {target}")
        if page.apply:
            el.set("href", target)
    elif NOTE_MARKER_RX.match(text) or "noteref" in (el.get("role") or "") + (el.get(f"{{{OPS_NS}}}type") or ""):
        page.add(el, "dead footnote marker removed (the note isn't in the book)", f"“{text.strip()}” → {scheme}:…")
        if page.apply:
            _keep_tail_remove(el)
    else:
        page.add(el, "dead link turned into plain text", f"“{text.strip()[:40]}”")
        if page.apply:
            _unwrap(el)


NCNAME_RX = re.compile(r"^[^\W\d][\w.-]*$")


def _ncx_ids(book: EpubBook, apply: bool) -> list[MarkupFix]:
    """toc.ncx ids must be XML names: '488eeaf8-...' (a bare UUID) becomes 'id-488eeaf8-...'."""
    found = []
    for path in ncx_docs(book):
        try:
            doc = book.get_doc(path)
        except etree.XMLSyntaxError:
            continue
        for el in doc.tree.getroot().iter("{*}navPoint", "{*}pageTarget", "{*}navTarget"):
            old = el.get("id")
            if old and not NCNAME_RX.match(old):
                new = "id-" + re.sub(r"[^\w.-]", "-", old)
                found.append(MarkupFix(path, "invalid id in the contents", f"{old} → {new}"))
                if apply:
                    el.set("id", new)
                    doc.dirty = True
    return found


def markup_summary(fixes: list[MarkupFix]) -> str:
    """Short multi-line summary of markup problems for the dialog/report."""
    if not fixes:
        return ""
    kinds = Counter(f.kind for f in fixes)
    docs = len({f.doc for f in fixes})
    return f"{plural(len(fixes), 'problem')} in {plural(docs, 'chapter')}:\n" + "\n".join(
        f"  • {k} ×{n}" for k, n in kinds.most_common()
    )
