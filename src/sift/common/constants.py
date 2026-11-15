"""Shared constants: XML namespaces, tag groups and special characters."""

from __future__ import annotations

import re

OPF_NS = "http://www.idpf.org/2007/opf"


DC_NS = "http://purl.org/dc/elements/1.1/"


CONT_NS = "urn:oasis:names:tc:opendocument:xmlns:container"


ENC_NS = "http://www.w3.org/2001/04/xmlenc#"


XML_NS = "http://www.w3.org/XML/1998/namespace"


BLOCK = {
    "p",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "li",
    "blockquote",
    "dd",
    "dt",
    "td",
    "th",
    "figcaption",
    "caption",
    "div",
    "address",
}


SKIP = {"script", "style", "code", "pre", "kbd", "samp", "tt", "svg", "math", "head", "title", "rt", "rp", "textarea"}


OBJECTS = {"img", "image", "object", "video", "audio", "iframe", "input", "embed", "canvas"}


BREAKS = BLOCK | {
    "br",
    "hr",
    "body",
    "section",
    "article",
    "aside",
    "header",
    "footer",
    "nav",
    "figure",
    "ul",
    "ol",
    "dl",
    "table",
    "thead",
    "tbody",
    "tfoot",
    "tr",
    "hgroup",
    "details",
    "summary",
    "main",
}


# Elements that hold blocks but are no paragraph themselves; text written straight into them
# (<body>Text<br/>more</body>) is still checked, as one paragraph per element.
CONTAINERS = BREAKS - BLOCK - {"br", "hr"}


CONTENT_TYPES = {"application/xhtml+xml", "text/html"}


FONT_OBFUSCATION = {"http://www.idpf.org/2008/embedding", "http://ns.adobe.com/pdf/enc#RC"}


MAX_UNCOMPRESSED = 1_500_000_000  # zip-bomb guard


MAX_PACKAGE = 32_000_000  # container.xml or .opf read on their own (listing books); real ones are KBs


MAX_DEPTH = 500  # element nesting; real chapters use a few dozen levels, and tree walks are recursive


V_BREAK, V_OBJECT = "\n", "\ufffc"  # virtual characters (never editable)


ITALIC, FOREIGN = 1, 2  # segment style flags


ITALIC_TAGS = {"i", "em", "cite", "dfn", "var"}


ITALIC_CLASS = re.compile(r"ital|foreign", re.I)


SPECIAL_CLASS = re.compile(
    r"poem|poetry|verse|stanza|lyric|song|\bline|indent|signat|letter|"
    r"epigraph|salut|dedic|address|center|right|break|scene|sep|orn|"
    r"transition|dinkus",
    re.I,
)


SEPARATOR_RX = re.compile(r"^[\s\-\u2010-\u2015*~#•·=_+◇◆⁂§]*$")


OPS_NS = "http://www.idpf.org/2007/ops"
