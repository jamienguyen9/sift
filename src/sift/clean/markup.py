"""Optional page-structure repair, offered at the end: invalid tags, attributes and links."""

from __future__ import annotations

import posixpath
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Optional

from lxml import etree

from sift.common.constants import OPS_NS
from sift.epub.book import EpubBook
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


def repair_markup(book: EpubBook, apply: bool) -> list[MarkupFix]:
    """Find page-structure problems (and fix them if apply): copied nav bars, HTML5 tags in old
    XHTML, blocks inside headings or paragraphs, align="...", scraper attributes, and links
    into a browser extension."""
    found: list[MarkupFix] = []
    ids = {
        d.href: {e.get("id") for e in d.tree.iter() if isinstance(e.tag, str) and e.get("id")}
        for d in book.docs
        if d.in_spine
    }
    epub3 = book.epub_version.startswith("3")
    for d in (d for d in book.docs if d.in_spine):
        fixes: list[MarkupFix] = []
        root = d.tree.getroot()
        legacy = not epub3 or "XHTML 1" in (d.tree.docinfo.public_id or "")
        headings = {
            _letters("".join(h.itertext()))
            for h in root.iter()
            if isinstance(h.tag, str) and local(h.tag) in {"h1", "h2", "h3", "h4", "h5", "h6", "title"}
        }
        headings.discard("")

        def add(kind: str, detail: str) -> None:
            fixes.append(MarkupFix(d.href, kind, detail, el))

        for el in list(root.iter()):
            if not isinstance(el.tag, str) or (apply and el.getroottree().getroot() is not root):
                continue  # comment/PI, or removed along with an ancestor
            name = local(el.tag)
            parent = el.getparent()
            # 1. a copied website nav bar (the book's own navs have an epub:type)
            if name == "nav" and parent is not None and not _book_nav(el):
                words = _letters("".join(el.itertext()))
                if not words or words in headings or any(words in h or h in words for h in headings):
                    add(
                        "website navigation bar removed",
                        f'<nav class="{el.get("class", "")}"> repeating the chapter title',
                    )
                    if apply:
                        _keep_tail_remove(el)
                    continue
            # 2. HTML5-only tags in an XHTML 1.x chapter
            if legacy and (name in HTML5_BLOCK or name in HTML5_INLINE):
                new = "div" if name in HTML5_BLOCK else "span"
                add("HTML5-only tag in an older-format chapter", f"<{name}> → <{new}>")
                if apply:
                    _rename(el, new)
                name = new
            # 2b. presentational tags: <strike>, <center>, <font> (and <s>, <u> in XHTML 1.1)
            swap = OBSOLETE.get(name) or (LEGACY_ONLY.get(name) if legacy else None)
            if swap:
                new, css = swap
                new = "span" if legacy and new == "s" else new
                color = el.get("color") if name == "font" else None
                css = f"color: {color}" if color else css
                add("obsolete presentational tag", f"<{name}> → <{new}>")
                if apply:
                    _rename(el, new)
                    for a in ("color", "face", "size") if name == "font" else ():
                        el.attrib.pop(a, None)
                    if css:
                        _add_style(el, css)
                name = new
            # 2c. a tag no HTML has (a site's own <subtxt> around its watermark): the text stays
            if name not in HTML_TAGS and etree.QName(el).namespace in (XHTML_NS, None) and parent is not None:
                add("tag that isn't HTML taken out (its text kept)", f"<{name}>")
                if apply:
                    _unwrap(el)
                continue
            # 3. a block inside a heading / paragraph / inline tag
            if parent is not None and name in MOVABLE_BLOCKS and local(parent.tag) in INLINE_ONLY:
                add("block nested inside a heading or paragraph", f"<{name}> inside <{local(parent.tag)}> → <span>")
                if apply:
                    _rename(el, "span")
            # 4. attributes the format doesn't allow
            align = el.get("align")
            if align is not None:
                css = (
                    f"float: {align.lower()}"
                    if name == "img" and align.lower() in ("left", "right")
                    else f"text-align: {align.lower()}"
                    if align.lower() in ("left", "right", "center", "justify")
                    else ""
                )
                add("obsolete align attribute", f'align="{align}" → {css or "removed"}')
                if apply:
                    del el.attrib["align"]
                    if css:
                        _add_style(el, css)
            if legacy:
                bad = [
                    a for a in el.attrib if a == "role" or a.startswith(("aria-", "data-")) or a == f"{{{OPS_NS}}}type"
                ]
                if bad:
                    add("attribute not allowed in this format", ", ".join(etree.QName(a).localname for a in bad))
                    if apply:
                        for a in bad:
                            del el.attrib[a]
            # 5. links that point into someone's browser or disk
            href = el.get("href") if name == "a" else None
            m = re.match(r"([a-z][\w+.-]*):", href or "", re.I)
            if href and m and m.group(1).lower() not in SAFE_SCHEMES:
                frag = href.split("#", 1)[1] if "#" in href else ""
                target = (
                    f"#{frag}"
                    if frag in ids[d.href]
                    else next(
                        (
                            posixpath.relpath(h, posixpath.dirname(d.href)) + f"#{frag}"
                            for h, s in ids.items()
                            if frag and frag in s
                        ),
                        None,
                    )
                )
                text = "".join(el.itertext())
                if target:
                    add("broken link repaired", f"{m.group(1)}:… → {target}")
                    if apply:
                        el.set("href", target)
                elif NOTE_MARKER_RX.match(text) or "noteref" in (el.get("role") or "") + (
                    el.get(f"{{{OPS_NS}}}type") or ""
                ):
                    add(
                        "dead footnote marker removed (the note isn't in the book)",
                        f"“{text.strip()}” → {m.group(1)}:…",
                    )
                    if apply:
                        _keep_tail_remove(el)
                else:
                    add("dead link turned into plain text", f"“{text.strip()[:40]}”")
                    if apply:
                        _unwrap(el)
        if apply and fixes:
            d.dirty = True
        found.extend(fixes)
    found.extend(_ncx_ids(book, apply))
    missing = missing_targets(book)
    for target, page in sorted(missing.items()):
        found.append(MarkupFix(page, "contents entry or link to a missing file removed", posixpath.basename(target)))
    for href in book.html_chapters():
        found.append(MarkupFix(href, "HTML chapter written as XHTML", "what EPUB readers expect"))
    if apply:
        if missing:
            unlink(book, set(missing))
        book.use_xhtml()
    return found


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
    return f"{len(fixes)} problem(s) in {docs} chapter(s):\n" + "\n".join(
        f"  • {k} ×{n}" for k, n in kinds.most_common()
    )
