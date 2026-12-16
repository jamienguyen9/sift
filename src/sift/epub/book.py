"""Load an EPUB: read the ZIP, parse each chapter, and split it into Paragraphs.
A Paragraph is one block (p, h1, li...) as a string; its Segments map each character back to
its XML text node, so fixes are written to the right place without touching the markup."""

from __future__ import annotations

import bisect
import copy
import posixpath
import re
import zipfile
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterator, Optional, Union
from urllib.parse import unquote

from lxml import etree

from sift.common.constants import (
    BLOCK,
    BREAKS,
    CONT_NS,
    CONTAINERS,
    CONTENT_TYPES,
    DC_NS,
    ENC_NS,
    FONT_OBFUSCATION,
    FOREIGN,
    ITALIC,
    ITALIC_CLASS,
    ITALIC_TAGS,
    MAX_DEPTH,
    MAX_UNCOMPRESSED,
    OBJECTS,
    OPF_NS,
    SKIP,
    V_BREAK,
    V_OBJECT,
    XML_NS,
)
from sift.common.errors import EpubError
from sift.common.textutil import normalize_lang, plural, squash, visible_text
from sift.epub.htmlparse import XHTML_NS, parse_html, to_html, to_xhtml
from sift.epub.xmlutil import local, numeric_entities


@dataclass
class Segment:
    """A piece of paragraph text that lives in el.text or el.tail (attr None: a virtual character)."""

    el: etree._Element
    attr: Optional[str]
    start: int
    end: int
    flags: int = 0


@dataclass
class Paragraph:
    """One block of text plus the map back to its XML text nodes."""

    doc: "ContentDoc"
    index: int
    block: etree._Element
    segments: list[Segment]
    text: str
    virtual: frozenset[int]
    meta: bool = False  # page <title> / table-of-contents label, not body text
    role: str = ""  # 'lang', 'title' or 'author' for package values; '' otherwise
    _squashed: Optional[str] = field(default=None, init=False, repr=False, compare=False)
    _visible: Union[tuple[str, list[int]], bool, None] = field(default=None, init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        self._starts = [s.start for s in self.segments]

    @property
    def squashed(self) -> str:
        """text with zero-width characters gone and spaces collapsed (several checkers need it)."""
        if self._squashed is None:
            self._squashed = squash(self.text)
        return self._squashed

    @property
    def visible(self) -> tuple[str, Optional[list[int]]]:
        """text without stray zero-width characters, and where each character came from (None if
        the same): checks match on what the reader sees (textutil.visible_text, span_back)."""
        if self._visible is None:  # not worked out yet
            view, keep = visible_text(self.text)
            self._visible = (view, keep) if keep is not None else False  # most paragraphs: no copy kept
        return self._visible if isinstance(self._visible, tuple) else (self.text, None)

    def flags_at(self, i: int) -> int:
        """Style flags (ITALIC, FOREIGN) of the character at offset i."""
        k = bisect.bisect_right(self._starts, i) - 1
        return self.segments[k].flags if 0 <= k < len(self.segments) else 0

    def touches_virtual(self, s: int, e: int) -> bool:
        """True if [s, e) includes a virtual character (<br>, image...)."""
        return any(k in self.virtual for k in range(s, e))

    def crosses_segments(self, s: int, e: int) -> bool:
        """True if [s, e) spans more than one text node."""
        if e <= s:
            return False
        return bisect.bisect_right(self._starts, s) != bisect.bisect_right(self._starts, e - 1)


@dataclass
class ContentDoc:
    """One parsed file of the book (chapter, TOC or package file)."""

    href: str
    label: str
    tree: etree._ElementTree
    paragraphs: list[Paragraph] = field(default_factory=list)
    dirty: bool = False
    in_spine: bool = True
    zw_heavy: bool = False  # chapter fingerprinted with zero-width characters
    html: bool = False  # read as loose HTML because it wasn't valid XHTML (see htmlparse.py)
    title: str = ""  # chapter title for people: from the contents, else its first heading

    @property
    def short(self) -> str:
        """Short name for lists: 'Ch. 437', else the title or file name, cut to 24 characters."""
        m = CHAPTER_NO_RX.search(self.title)
        if m:
            return f"Ch. {m.group(1) or m.group(2)}"
        name = self.title or posixpath.splitext(self.label)[0]
        return name if len(name) <= 24 else name[:23] + "…"

    @property
    def name(self) -> str:
        """Title and file name: 'Chapter 437: Nothing (0436_437.xhtml)', or just the file name."""
        return f"{self.title} ({self.label})" if self.title else self.label


def el_flags(el: etree._Element, lang: str, inherited: int = 0) -> int:
    """Add the ITALIC/FOREIGN flags that element el sets for its text."""
    f = inherited
    if local(el.tag) in ITALIC_TAGS or ITALIC_CLASS.search(el.get("class") or ""):
        f |= ITALIC
    el_lang = el.get("lang") or el.get(f"{{{XML_NS}}}lang")
    if el_lang:
        f = (f | FOREIGN) if normalize_lang(el_lang).split("-")[0] != lang else (f & ~FOREIGN)
    return f


def collect(block: etree._Element, lang: str) -> tuple[str, list[Segment], frozenset[int]]:
    """Join a block's text into one string, remembering which text node each character came from."""
    parts: list[str] = []
    segs: list[Segment] = []
    virtual: set[int] = set()
    pos = 0
    base = 0
    for a in reversed(list(block.iterancestors())):
        base = el_flags(a, lang, base)
    base = el_flags(block, lang, base)

    def add(el: etree._Element, attr: Optional[str], s: Optional[str], flags: int) -> None:
        nonlocal pos
        if s:
            segs.append(Segment(el, attr, pos, pos + len(s), flags))
            parts.append(s)
            if attr is None:
                virtual.update(range(pos, pos + len(s)))
            pos += len(s)

    def walk(el: etree._Element, flags: int) -> None:
        add(el, "text", el.text, flags)
        for child in el:
            name = local(child.tag)
            if name in BREAKS:
                add(child, None, V_BREAK, flags)
            elif name in SKIP or name in OBJECTS:
                add(child, None, V_OBJECT, flags)
            elif name and name != "wbr":
                walk(child, el_flags(child, lang, flags))
            add(child, "tail", child.tail, flags)

    walk(block, base)
    return "".join(parts), segs, frozenset(virtual)


WORD_COUNT_RX = re.compile(r"\w+")
CHAPTER_NO_RX = re.compile(r"(?i)\b(?:chapter|chap|ch|episode|ep)\.?\s*(\d+)|^\s*(\d+)\s*(?:$|[-:.)\]\u2013\u2014])")
HEADINGS = {"h1", "h2", "h3", "h4", "h5", "h6"}

# What a damaged or unusual ZIP can raise: bad CRC or deflate data, truncation,
# unsupported compression, encrypted entries.
ZIP_ERRORS = (zipfile.BadZipFile, zipfile.LargeZipFile, zlib.error, EOFError, NotImplementedError, RuntimeError)


def xml_parser() -> etree.XMLParser:
    """Safe XML parser for untrusted books: no entities, no DTD, no network.
    Use it for every parse: lxml's defaults once allowed local file reads (CVE-2026-41066)."""
    return etree.XMLParser(resolve_entities=False, load_dtd=False, no_network=True, huge_tree=True)


class TooDeep(etree.XMLSyntaxError):
    """A document nested deeper than MAX_DEPTH: refused like broken XML, so every caller skips it."""

    def __str__(self) -> str:
        return self.msg  # no '(line 1)': the whole document is the problem


_DEEPER_THAN_MAX = "boolean(" + "/*" * (MAX_DEPTH + 1) + ")"  # an element below MAX_DEPTH levels (fast, in C)


def check_depth(root: etree._Element) -> None:
    """Raise TooDeep for absurd nesting: tree walks recurse, and Python stops at about 1,000 levels."""
    if root.xpath(_DEEPER_THAN_MAX):
        raise TooDeep(f"elements nested more than {MAX_DEPTH} deep", 0, 1, 0)


def parse_xml(raw: bytes) -> etree._Element:
    """Parse a book file as XML: HTML entities made numeric, the safe parser, the depth limit."""
    root = etree.fromstring(numeric_entities(raw), xml_parser())
    check_depth(root)
    return root


class EpubBook:
    """Raw ZIP entries plus parsed spine documents."""

    def __init__(self, path: Path) -> None:
        self.path = path
        try:
            with zipfile.ZipFile(path) as zf:
                seen: set[str] = set()
                self.infos: list[zipfile.ZipInfo] = []
                for i in zf.infolist():  # drop duplicate entries (first one wins)
                    i.filename = i.filename.replace("\\", "/")  # some Windows tools write "Text\\ch1.xhtml"
                    if i.filename not in seen and not i.is_dir():
                        seen.add(i.filename)
                        self.infos.append(i)
                if sum(i.file_size for i in self.infos) > MAX_UNCOMPRESSED:
                    raise EpubError("EPUB expands to more than 1.5 GB; refusing to load it.")
                self.data = {i.filename: zf.read(i) for i in self.infos}
        except ZIP_ERRORS as e:
            raise EpubError(f"Not a valid ZIP/EPUB: {e}") from e
        except OSError as e:
            raise EpubError(f"Could not read the file: {e}") from e
        if "META-INF/container.xml" not in self.data:
            raise EpubError("META-INF/container.xml missing")
        try:
            self._check_drm()
            container = etree.fromstring(self.data["META-INF/container.xml"], xml_parser())
            rf = container.find(f".//{{{CONT_NS}}}rootfile")
            if rf is None or rf.get("full-path") not in self.data:
                raise EpubError("container.xml does not point to an OPF file")
            self.opf_path = rf.get("full-path")
            self.opf = etree.fromstring(numeric_entities(self.data[self.opf_path]), xml_parser())
        except etree.XMLSyntaxError as e:
            raise EpubError(f"Broken package XML: {e}") from e
        self.language = normalize_lang(self.opf.findtext(f".//{{{DC_NS}}}language") or "")
        self.epub_version = self.opf.get("version", "2.0")
        self.spine = self._spine()
        if not self.spine:
            raise EpubError("No XHTML content documents found in the spine")
        self.docs: list[ContentDoc] = []
        self.errors: list[str] = []
        self.word_count = 0
        self._index: dict[str, ContentDoc] = {}  # docs by path (see _indexed)
        self._index_for: Optional[list[ContentDoc]] = None

    def _check_drm(self) -> None:
        """Refuse DRM-encrypted books (font obfuscation is fine)."""
        enc = self.data.get("META-INF/encryption.xml")
        if enc:
            for ed in etree.fromstring(enc, xml_parser()).iter(f"{{{ENC_NS}}}EncryptedData"):
                m = ed.find(f"{{{ENC_NS}}}EncryptionMethod")
                if m is None or m.get("Algorithm") not in FONT_OBFUSCATION:
                    raise EpubError("EPUB is DRM-encrypted; it cannot be edited.")

    def _spine(self) -> list[str]:
        """Chapter files in reading order; also finds the TOC files."""
        base = posixpath.dirname(self.opf_path)
        manifest = {}
        for it in self.opf.iter(f"{{{OPF_NS}}}item"):
            href = unquote(it.get("href", "")).split("#")[0]
            manifest[it.get("id")] = (posixpath.normpath(posixpath.join(base, href)), it.get("media-type", ""))
        self.media_types = {href: mt for href, mt in manifest.values()}  # decides how chapters are written
        out: list[str] = []
        for ref in self.opf.iter(f"{{{OPF_NS}}}itemref"):
            href, mt = manifest.get(ref.get("idref"), ("", ""))
            if href and mt in CONTENT_TYPES and href in self.data and href not in out:
                out.append(href)
        # toc.ncx and the EPUB 3 nav page hold the chapter titles readers show.
        self.toc_docs: list[str] = []
        self.nav_href: Optional[str] = None  # the EPUB 3 nav page, in the spine or not
        for it in self.opf.iter(f"{{{OPF_NS}}}item"):
            href, mt = manifest[it.get("id")]
            is_nav = "nav" in (it.get("properties") or "").split()
            if is_nav and href in self.data:
                self.nav_href = href
            if (
                href in self.data
                and href not in out
                and href not in self.toc_docs
                and (mt == "application/x-dtbncx+xml" or (is_nav and mt in CONTENT_TYPES))
            ):
                self.toc_docs.append(href)
        return out

    def refresh_package(self) -> None:
        """Read the reading order, media types and contents files again after the package was edited."""
        self.opf = self.opf_doc().tree.getroot()
        self.spine = self._spine()

    def parse_content(self, href: str) -> tuple[etree._ElementTree, bool]:
        """A chapter's tree, and True if it had to be read as loose HTML.
        Raises etree.XMLSyntaxError if it can't be read either way (TooDeep if nested absurdly deep)."""
        try:
            root = etree.fromstring(numeric_entities(self.data[href]), xml_parser())
        except etree.XMLSyntaxError as e:
            try:
                return parse_html(self.data[href]), True
            except ValueError:
                raise e from None
        check_depth(root)  # well-formed but too deep: the HTML reader would refuse it too
        return root.getroottree(), False

    def _note_empty_files(self) -> None:
        """Files in the book with nothing in them: EPUBCheck calls these fatal, some readers refuse them."""
        for href in self.media_types:
            if href in self.data and not self.data[href]:
                self.errors.append(f"{href}: empty file listed in the book")

    def load(self, lang: str, tick: Callable[[], None] = lambda: None) -> None:
        """Parse every spine document (full read before any UI is shown)."""
        self._note_empty_files()
        as_html: list[str] = []
        for href in self.spine:
            if self._load_chapter(href, lang):
                as_html.append(posixpath.basename(href))
            tick()
        if not self.docs:
            first = next((e for e in self.errors if "skipped" in e), "")  # say why, e.g. nested too deep
            raise EpubError("None of the content documents could be parsed" + (f" ({first})" if first else ""))
        self._note_loose_html(as_html)
        self._add_package_fields()
        self._load_toc(lang)
        self._add_lang_attrs()
        self._add_titles()

    def _load_chapter(self, href: str, lang: str) -> bool:
        """Read one spine document into docs (or errors). True if it was read as loose HTML."""
        try:
            tree, html = self.parse_content(href)
        except TooDeep as e:
            self.errors.append(f"{href}: {e}; skipped")
            return False
        except etree.XMLSyntaxError as e:
            self.errors.append(f"{href}: not well-formed XML or HTML, skipped ({e})")
            return False
        doc = ContentDoc(href, posixpath.basename(href), tree, html=html)
        body = tree.xpath("//*[local-name()='body']")
        for el in body[0].iter() if body else []:
            name = local(el.tag)
            if name not in BLOCK and name not in CONTAINERS:
                continue
            if any(local(a.tag) in SKIP for a in el.iterancestors()):
                continue
            text, segs, virtual = collect(el, lang)  # a container's own blocks are virtual breaks here
            if name == "p" or text.strip(V_BREAK + V_OBJECT + " \t\r\u00a0"):
                doc.paragraphs.append(Paragraph(doc, len(doc.paragraphs), el, segs, text, virtual))
                self.word_count += len(WORD_COUNT_RX.findall(text))
        self._add_meta(doc, tree.xpath("//*[local-name()='head']/*[local-name()='title']"), lang)
        self.docs.append(doc)
        return html

    def _note_loose_html(self, as_html: list[str]) -> None:
        """Say which chapters weren't XHTML."""
        if as_html:
            names = ", ".join(as_html[:3]) + (f" and {len(as_html) - 3} more" if len(as_html) > 3 else "")
            self.errors.append(
                f"{plural(len(as_html), 'chapter')} written as loose HTML, not XHTML ({names}): read as HTML; "
                "changed ones are written as XHTML (or HTML if the book declares them text/html)"
            )

    def _add_package_fields(self) -> None:
        """The package language, title and authors, as meta paragraphs."""
        opf = self.opf_doc()
        for el in opf.tree.iter(f"{{{DC_NS}}}language"):
            if el.text and el.text.strip() != normalize_lang(el.text):
                self._add_package_field(opf, el, "lang")
        for tag, role in (("title", "title"), ("creator", "author")):  # checked for scraper leftovers
            for el in opf.tree.iter(f"{{{DC_NS}}}{tag}"):
                if el.text and el.text.strip() and not len(el):
                    self._add_package_field(opf, el, role)

    def _load_toc(self, lang: str) -> None:
        """Read the contents documents (nav, toc.ncx) as meta paragraphs."""
        for href in self.toc_docs:
            html = False
            try:
                if self.media_types.get(href) in CONTENT_TYPES:  # the EPUB 3 nav page may be loose HTML too
                    tree, html = self.parse_content(href)
                else:
                    tree = parse_xml(self.data[href]).getroottree()
            except etree.XMLSyntaxError as e:
                self.errors.append(f"{href}: not well-formed XML, table of contents not checked ({e})")
                continue
            doc = ContentDoc(href, posixpath.basename(href), tree, in_spine=False, html=html)
            self._add_meta(
                doc,
                tree.xpath(
                    "//*[local-name()='text' or local-name()='title' or "
                    "(local-name()='a' and ancestor::*[local-name()='nav'])]"
                ),
                lang,
            )
            for p in doc.paragraphs:  # the book title in toc.ncx
                if local(p.block.getparent().tag) == "docTitle":
                    p.role = "title"
            self.docs.append(doc)

    def _add_titles(self) -> None:
        """Give each chapter a title: its contents label, else its first heading or <title>."""
        labels: dict[str, str] = {}
        for doc in self.docs:
            if doc.in_spine:
                continue
            base = posixpath.dirname(doc.href)
            for p in doc.paragraphs:
                if p.role:
                    continue
                if local(p.block.tag) == "a":
                    href = p.block.get("href")
                else:  # toc.ncx: <navPoint><navLabel><text>, then <content src>
                    point = p.block.getparent().getparent() if p.block.getparent() is not None else None
                    content = point.find("{*}content") if point is not None else None
                    href = content.get("src") if content is not None else None
                if href:
                    target = posixpath.normpath(posixpath.join(base, unquote(href.split("#")[0])))
                    labels.setdefault(target, squash(p.text))  # no zero-width characters in titles
        for doc in self.docs:
            if not doc.in_spine:
                continue
            heading = next((p for p in doc.paragraphs[:5] if not p.meta and local(p.block.tag) in HEADINGS), None)
            page = next((p for p in doc.paragraphs if p.meta), None)
            text = labels.get(doc.href) or (heading.text if heading else "") or (page.text if page else "")
            doc.title = squash(text.replace(V_BREAK, " ").replace(V_OBJECT, ""))[:80]

    def _add_lang_attrs(self) -> None:
        """'xml:lang="en_US"' on a document root is an EPUBCheck error; expose it as fixable."""
        for doc in self.docs:
            root = doc.tree.getroot()
            for name in (f"{{{XML_NS}}}lang", "lang"):
                v = root.get(name)
                if v and v != normalize_lang(v) and normalize_lang(v):
                    seg = Segment(root, "@" + name, 0, len(v))
                    doc.paragraphs.append(
                        Paragraph(doc, len(doc.paragraphs), root, [seg], v, frozenset(), meta=True, role="lang")
                    )

    @staticmethod
    def _add_package_field(opf: ContentDoc, el: etree._Element, role: str) -> None:
        """Add one package metadata value (language, title, author) as a meta paragraph."""
        seg = Segment(el, "text", 0, len(el.text))
        opf.paragraphs.append(
            Paragraph(opf, len(opf.paragraphs), el, [seg], el.text, frozenset(), meta=True, role=role)
        )

    @staticmethod
    def _add_meta(doc: ContentDoc, elements: list, lang: str) -> None:
        """Add page titles / TOC labels as 'meta' paragraphs."""
        for el in elements:
            text, segs, virtual = collect(el, lang)
            if text.strip():
                doc.paragraphs.append(Paragraph(doc, len(doc.paragraphs), el, segs, text, virtual, meta=True))

    def paragraphs(self) -> Iterator[Paragraph]:
        """Body paragraphs only (titles and TOC labels are excluded from statistics)."""
        for d in self.docs:
            yield from (p for p in d.paragraphs if not p.meta)

    def _indexed(self) -> dict[str, ContentDoc]:
        """Docs by path, rebuilt when the list is replaced or grows (searching the list each time was slow)."""
        if self._index_for is not self.docs or len(self._index) != len(self.docs):
            self._index = {}
            for d in self.docs:
                self._index.setdefault(d.href, d)  # first one wins, as a search would
            self._index_for = self.docs
        return self._index

    def get_doc(self, href: str) -> ContentDoc:
        """The parsed document for href, parsing it now if no step has needed it yet."""
        found = self._indexed().get(href)
        if found is not None:
            return found
        html = False
        if self.media_types.get(href) in CONTENT_TYPES:
            tree, html = self.parse_content(href)
        else:
            tree = parse_xml(self.data[href]).getroottree()
        doc = ContentDoc(href, posixpath.basename(href), tree, in_spine=href in self.spine, html=html)
        self.docs.append(doc)
        self._index[href] = doc  # keeps the index in step without a rebuild
        return doc

    def opf_doc(self) -> ContentDoc:
        """The parsed package file (content.opf), shared by every step that edits it."""
        return self.get_doc(self.opf_path)

    def set_entry(self, name: str, data: bytes) -> None:
        """Add or replace a file inside the book (e.g. a cover image)."""
        if name not in self.data:
            info = zipfile.ZipInfo(name, date_time=(2000, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            self.infos.append(info)
        self.data[name] = data

    def remove_entry(self, name: str) -> None:
        """Remove a file from the book."""
        self.infos = [i for i in self.infos if i.filename != name]
        self.data.pop(name, None)
        self.docs = [d for d in self.docs if d.href != name]

    def remove_entries(self, names: set[str]) -> None:
        """Remove many files at once (faster than calling remove_entry in a loop)."""
        self.infos = [i for i in self.infos if i.filename not in names]
        for name in names:
            self.data.pop(name, None)
        self.docs = [d for d in self.docs if d.href not in names]

    def clone(self) -> "EpubBook":
        """A separate copy from the file's original bytes (unsaved edits are not copied)."""
        new = copy.copy(self)
        new.data, new.infos, new.docs, new.errors = dict(self.data), list(self.infos), [], []
        return new

    def entry_bytes(self, name: str, dirty: Optional[dict[str, ContentDoc]] = None) -> bytes:
        """Bytes to write for a ZIP entry (rebuilt from the tree only if it changed).
        When writing many entries, call dirty_docs() once and pass its result as dirty."""
        d = (self.dirty_docs() if dirty is None else dirty).get(name)
        if d is None:
            return self.data[name]
        if d.html:  # write it the way the book declares it: HTML stays HTML, anything else is XHTML
            return to_html(d.tree) if self.writes_html(name) else to_xhtml(d.tree, self.epub_version.startswith("3"))
        return etree.tostring(d.tree, encoding="utf-8", xml_declaration=True)

    def writes_html(self, name: str) -> bool:
        """True if a changed file is written as plain HTML (read as HTML and declared text/html)."""
        d = self._indexed().get(name)
        return d is not None and d.html and self.media_types.get(name) == "text/html"

    def use_xhtml(self) -> list[str]:
        """Declare every text/html chapter as XHTML and write loose-HTML ones as XHTML
        (KEPUB needs it; page-structure repair does it). Returns the files changed."""
        changed = []
        for href in [*self.spine, *self.toc_docs]:  # a fresh, unloaded book: find loose HTML first
            try:
                self.get_doc(href)
            except (etree.XMLSyntaxError, KeyError):
                pass
        opf = self.opf_doc()
        base = posixpath.dirname(self.opf_path)
        for it in opf.tree.iter(f"{{{OPF_NS}}}item"):
            href = posixpath.normpath(posixpath.join(base, unquote(it.get("href", "")).split("#")[0]))
            if it.get("media-type") != "text/html" or href not in self.data:
                continue
            try:
                doc = self.get_doc(href)
            except etree.XMLSyntaxError:
                continue  # unreadable: left exactly as it was
            if doc.html or etree.QName(doc.tree.getroot()).namespace == XHTML_NS:
                it.set("media-type", "application/xhtml+xml")
                self.media_types[href] = "application/xhtml+xml"
                opf.dirty = True
                changed.append(href)
        for d in self.docs:
            if d.html:  # chapters and the contents page alike
                d.dirty = True
                changed.append(d.href)
        return sorted(set(changed))

    def html_chapters(self) -> list[str]:
        """Chapters use_xhtml would still change: declared text/html, or loose HTML not yet rewritten."""
        loose = {d.href for d in self.docs if d.html and not d.dirty}
        return sorted(loose | {h for h, mt in self.media_types.items() if mt == "text/html" and h in self.data})

    def dirty_docs(self) -> dict[str, ContentDoc]:
        """Changed documents by path."""
        return {d.href: d for d in self.docs if d.dirty}
