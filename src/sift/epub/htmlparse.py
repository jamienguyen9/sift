"""Chapters written as loose HTML (unclosed <br>, <p> without </p>) instead of XHTML.
They are read with a forgiving HTML parser into the same XHTML tree as other chapters,
and written back as XHTML or HTML depending on what the book declares them to be."""

from __future__ import annotations

import copy
import re

import lxml.html
from lxml import etree

from sift.common.textutil import NOT_XML

XHTML_NS = "http://www.w3.org/1999/xhtml"
SVG_NS = "http://www.w3.org/2000/svg"
MATHML_NS = "http://www.w3.org/1998/Math/MathML"
PREFIXES = {
    "xml": "http://www.w3.org/XML/1998/namespace",
    "xlink": "http://www.w3.org/1999/xlink",
    "epub": "http://www.idpf.org/2007/ops",
}
XML_NAME = re.compile(r"^[A-Za-z_][\w.-]*$")
# The HTML parser lowercases names; SVG needs these exact spellings (viewBox scales covers)
SVG_NAMES = {
    n.lower(): n
    for n in (
        "viewBox preserveAspectRatio clipPath clipPathUnits foreignObject linearGradient radialGradient "
        "gradientUnits gradientTransform patternUnits patternTransform textPath markerWidth markerHeight "
        "refX refY stdDeviation baseFrequency"
    ).split()
}
EPUB2_DOCTYPE = '<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.1//EN" "http://www.w3.org/TR/xhtml11/DTD/xhtml11.dtd">'
MAX_DEPTH = 500  # real chapters nest a few dozen levels at most
SENTINEL = "sift-prefixed-"  # stands in for "epub:" and friends while writing HTML
CHARSET = re.compile(rb"""(?:encoding|charset)\s*=\s*["']?([A-Za-z0-9_.:-]+)""", re.I)


def guess_encoding(raw: bytes) -> str:
    """The encoding the file says it uses, else UTF-8 if it decodes, else Windows-1252."""
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return "utf-16"
    if raw.startswith(b"\xef\xbb\xbf"):
        return "utf-8"
    m = CHARSET.search(raw[:2048])
    if m:
        name = m.group(1).decode("ascii", "replace")
        try:
            "".encode(name)
            return name
        except LookupError:
            pass
    try:
        raw.decode("utf-8")
        return "utf-8"
    except UnicodeDecodeError:
        return "cp1252"


def parse_html(raw: bytes) -> etree._ElementTree:
    """Parse loose HTML into an XHTML-namespaced tree. Raises ValueError if there is nothing to read."""
    parser = lxml.html.HTMLParser(encoding=guess_encoding(raw), no_network=True, huge_tree=True)
    try:
        src = lxml.html.document_fromstring(raw, parser=parser)
    except (etree.ParserError, etree.XMLSyntaxError, ValueError, LookupError) as e:
        raise ValueError(f"not readable as HTML either ({e})") from None
    nsmap = {None: XHTML_NS, "epub": PREFIXES["epub"], "xlink": PREFIXES["xlink"]}
    root = etree.Element(f"{{{XHTML_NS}}}html", nsmap=nsmap)
    _copy_attrs(src, root, XHTML_NS)
    stack = [(src, root, XHTML_NS, 0)]
    while stack:  # a loop, not recursion
        old, new, ns, depth = stack.pop()
        if depth > MAX_DEPTH:  # strict XML refuses this too; later steps would hit Python's limit
            raise ValueError(f"elements nested more than {MAX_DEPTH} deep")
        new.text = _clean(old.text)
        for child in old:
            if isinstance(child, etree._Comment):
                c = etree.Comment(_clean(child.text or "").replace("--", "- -").rstrip("-"))
                c.tail = _clean(child.tail)
                new.append(c)
                continue
            if not isinstance(child.tag, str):  # processing instructions and the like
                if child.tail:
                    _append_text(new, _clean(child.tail))
                continue
            name = child.tag.lower()
            if not XML_NAME.match(name):
                continue
            child_ns = SVG_NS if name == "svg" else MATHML_NS if name == "math" else ns
            if child_ns == SVG_NS:
                name = SVG_NAMES.get(name, name)
            own = {None: child_ns, "xlink": PREFIXES["xlink"]} if child_ns != ns else None  # <svg xmlns=...>
            el = etree.SubElement(new, f"{{{child_ns}}}{name}", nsmap=own)
            _copy_attrs(child, el, child_ns)
            el.tail = _clean(child.tail)
            stack.append((child, el, child_ns, depth + 1))
    _ensure_head(root)
    return etree.ElementTree(root)


def _ensure_head(root: etree._Element) -> None:
    """EPUB chapters need <head><title>: loose HTML often leaves them out."""
    head = root.find(f"{{{XHTML_NS}}}head")
    if head is None:
        head = etree.Element(f"{{{XHTML_NS}}}head")
        root.insert(0, head)
    if head.find(f"{{{XHTML_NS}}}title") is None:
        heading = next((h for h in root.iter(*(f"{{{XHTML_NS}}}h{k}" for k in range(1, 4)))), None)
        title = etree.Element(f"{{{XHTML_NS}}}title")
        title.text = " ".join("".join(heading.itertext()).split()) if heading is not None else ""
        head.insert(0, title)
    if root.find(f"{{{XHTML_NS}}}body") is None:
        etree.SubElement(root, f"{{{XHTML_NS}}}body")


def _clean(text: str | None) -> str | None:
    return NOT_XML.sub("", text) if text else text


def _append_text(el: etree._Element, text: str | None) -> None:
    if not text:
        return
    if len(el):
        el[-1].tail = (el[-1].tail or "") + text
    else:
        el.text = (el.text or "") + text


def _copy_attrs(old: etree._Element, new: etree._Element, ns: str) -> None:
    for name, value in old.attrib.items():
        if name == "xmlns" or name.startswith("xmlns:"):
            continue  # namespaces are set by the tree itself
        prefix, _, rest = name.rpartition(":")
        if prefix in PREFIXES and XML_NAME.match(rest):
            new.set(f"{{{PREFIXES[prefix]}}}{rest}", NOT_XML.sub("", value))
        elif not prefix and XML_NAME.match(name):
            new.set(SVG_NAMES.get(name, name) if ns == SVG_NS else name, NOT_XML.sub("", value))


def to_xhtml(tree: etree._ElementTree, epub3: bool) -> bytes:
    """Serialize as well-formed XHTML (what EPUB readers and Kobo's KEPUB engine expect)."""
    return etree.tostring(
        tree, encoding="utf-8", xml_declaration=True, doctype="<!DOCTYPE html>" if epub3 else EPUB2_DOCTYPE
    )


def to_html(tree: etree._ElementTree) -> bytes:
    """Serialize as plain HTML, like the original (for chapters the book declares as text/html)."""
    root = copy.deepcopy(tree.getroot())  # the book's own tree stays XHTML
    for el in root.iter():
        if isinstance(el.tag, str):
            el.tag = etree.QName(el).localname
            for name in [n for n in el.attrib if n.startswith("{")]:
                q = etree.QName(name)
                prefix = next((p for p, uri in PREFIXES.items() if uri == q.namespace), "")
                value = el.attrib.pop(name)
                if prefix:  # lxml won't take "epub:type" on a plain element: swap it in after
                    el.set(f"{SENTINEL}{prefix}-{q.localname}", value)
    etree.cleanup_namespaces(root)
    text = lxml.html.tostring(root, encoding="unicode", method="html")
    text = re.sub(rf" {SENTINEL}([a-z]+)-", r" \1:", text)
    if "charset" not in text[: text.find("</head>")]:
        text = text.replace("<head>", '<head><meta charset="utf-8">', 1)
    return ("<!DOCTYPE html>\n" + text).encode("utf-8")
