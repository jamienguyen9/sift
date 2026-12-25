"""Small lxml helpers used across the package."""

from __future__ import annotations

import functools
import html.entities
import itertools
import re
from typing import Optional

from lxml import etree

from sift.common.constants import BREAKS, SPECIAL_CLASS

NESTED_BLOCKS = BREAKS - {"br", "hr", "wbr"}


def local(tag: object) -> str:
    """Local tag name, or '' for comments/processing instructions."""
    return _localname(tag) if isinstance(tag, str) else ""


@functools.lru_cache(maxsize=4096)  # bounded: a hostile book can invent endless tag names
def _localname(tag: str) -> str:
    return etree.QName(tag).localname  # building a QName per call was a fifth of loading a book


_ENT = re.compile(rb"&([A-Za-z][A-Za-z0-9]*);")
_LITERAL = re.compile(rb"(<!\[CDATA\[.*?\]\]>|<!--.*?-->)", re.S)
_STRAY_AMP = re.compile(rb"&(?!#[0-9]+;|#[xX][0-9a-fA-F]+;|[A-Za-z][A-Za-z0-9]*;)")


def numeric_entities(raw: bytes) -> bytes:
    """Make HTML-ish text parse as XML: &nbsp; becomes &#160;, and a stray "&" (as in "Tom & Jerry")
    or an unknown entity becomes &amp;. Valid XML has neither, so it is never changed."""

    def sub(m: re.Match) -> bytes:
        n = m.group(1).decode()
        if n in {"amp", "lt", "gt", "quot", "apos"}:
            return m.group(0)
        text = html.entities.html5.get(n + ";")
        if text is None:
            return b"&amp;" + m.group(1) + b";"
        return "".join(f"&#{ord(c)};" for c in text).encode()

    def fix(text: bytes) -> bytes:
        return _STRAY_AMP.sub(b"&amp;", _ENT.sub(sub, text))

    if b"&" not in raw:
        return raw
    parts = _LITERAL.split(raw)  # CDATA and comments may hold "&" legally: leave them alone
    return b"".join(p if k % 2 else fix(p) for k, p in enumerate(parts))


def special_context(block: etree._Element) -> bool:
    """True inside verse, letters, epigraphs, centred text, scene breaks or blockquotes."""
    for e in itertools.chain([block], block.iterancestors()):
        if local(e.tag) == "blockquote" or SPECIAL_CLASS.search(e.get("class") or ""):
            return True
    return False


def has_id(el: etree._Element) -> bool:
    """True if the element or a descendant carries an id (possible link target)."""
    return any(isinstance(e.tag, str) and e.get("id") for e in el.iter())


def has_nested_blocks(el: etree._Element) -> bool:
    """True if el holds other blocks (their text is a separate paragraph)."""
    return any(local(e.tag) in NESTED_BLOCKS for e in el.iterdescendants())


def removable(el: etree._Element) -> bool:
    """True if deleting el loses only its own text: no link targets, no nested paragraphs.
    A page's <body> is never removable, even when it holds nothing but junk text."""
    return local(el.tag) != "body" and not has_id(el) and not has_nested_blocks(el)


def join_target(el: etree._Element) -> Optional[etree._Element]:
    """The <p> that can be appended to el, or None. Comments between are ignored; loose text is not."""
    if el.getparent() is None or (el.tail or "").strip():
        return None
    nxt = el.getnext()
    while nxt is not None and not isinstance(nxt.tag, str) and not (nxt.tail or "").strip():
        nxt = nxt.getnext()
    if nxt is None or not isinstance(nxt.tag, str) or local(nxt.tag) != "p" or (nxt.tail or "").strip():
        return None
    return nxt


def seg_get(el: etree._Element, attr: str) -> str:
    """Read el.text / el.tail, or an attribute when attr is '@{ns}name'."""
    return (el.get(attr[1:]) if attr.startswith("@") else getattr(el, attr)) or ""


def seg_set(el: etree._Element, attr: str, value: str) -> None:
    """Write el.text / el.tail, or an attribute when attr is '@{ns}name'."""
    if attr.startswith("@"):
        el.set(attr[1:], value)
    else:
        setattr(el, attr, value or None)
