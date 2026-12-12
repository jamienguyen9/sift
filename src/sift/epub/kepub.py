"""Convert to Kobo KEPUB, with kepubify if installed or a built-in converter."""

from __future__ import annotations

import posixpath
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import NamedTuple, Optional

from lxml import etree

from sift.common.constants import BLOCK, SKIP
from sift.common.filenames import scratch
from sift.epub.book import EpubBook
from sift.epub.metadata import point_at_cover_image
from sift.epub.writer import write_epub
from sift.epub.xmlutil import local

COVER_NAME = re.compile(r"(?:^|[^a-z])(?:cover|title)(?:page)?(?:[^a-z]|$)")
SENT = re.compile(r"[^.!?…]*(?:[.!?…]+['\"”’)\]]*\s*|$)")


def sentence_fragments(text: str) -> list[str]:
    """Split text into sentence pieces for Kobo spans (joined back, they give the exact text)."""
    frags = [f for f in SENT.findall(text) if f]
    assert "".join(frags) == text, "sentence split lost text"
    return frags


def kepubify_tree(tree: etree._ElementTree) -> None:
    """Add Kobo sentence spans and wrapper divs (like kepubify, ids differ)."""
    root = tree.getroot()
    ns = etree.QName(root).namespace

    def q(t: str) -> str:
        return f"{{{ns}}}{t}" if ns else t

    body = tree.xpath("//*[local-name()='body']")
    if not body or tree.xpath("boolean(//*[@class='koboSpan'] | //*[@id='book-columns'])"):
        return  # converted before (a cover page has the wrapper but no text to span)
    body = body[0]
    st = {"p": 0, "s": 0}

    def span(text: Optional[str]) -> etree._Element:
        st["s"] += 1
        sp = etree.Element(q("span"), {"class": "koboSpan", "id": f"kobo.{st['p']}.{st['s']}"})
        sp.text = text
        return sp

    def frags(text: str) -> tuple[str, list[str]]:
        lead = text[: len(text) - len(text.lstrip())]
        return lead, sentence_fragments(text[len(lead) :])

    def walk(el: etree._Element) -> None:
        name = local(el.tag)
        if name in BLOCK or name == "body":
            st["p"], st["s"] = st["p"] + 1, 0
        children = list(el)
        if el.text and el.text.strip():
            lead, fs = frags(el.text)
            el.text = lead or None
            for k, f in enumerate(fs):
                el.insert(k, span(f))
        for child in children:
            cname = local(child.tag)
            if cname == "img":
                sp = span(None)
                el.replace(child, sp)
                sp.append(child)
                sp.tail, child.tail = child.tail, None
                child = sp
            elif cname and cname not in SKIP:
                walk(child)
            if child.tail and child.tail.strip():
                lead, fs = frags(child.tail)
                child.tail = lead or None
                pos = el.index(child)
                for k, f in enumerate(fs):
                    el.insert(pos + 1 + k, span(f))

    walk(body)
    cols = etree.Element(q("div"), id="book-columns")
    inner = etree.SubElement(cols, q("div"), id="book-inner")
    inner.text, body.text = body.text, None
    for c in list(body):
        inner.append(c)
    body.append(cols)
    head = tree.xpath("//*[local-name()='head']")
    if head:
        style = etree.SubElement(head[0], q("style"), type="text/css")
        style.text = "div#book-inner { margin-top: 0; margin-bottom: 0; }"


def starts_with_cover(book: EpubBook) -> bool:
    """True if the first spine file is a cover or title page, even a non-linear one kepubify looks past."""
    name = posixpath.basename(book.spine[0]).lower() if book.spine else ""
    return COVER_NAME.search(name) is not None  # whole words: 'Discovery.xhtml' is a chapter


class Converted(NamedTuple):
    """Which converter made a KEPUB, and why kepubify wasn't used if it failed."""

    tool: str  # "kepubify" or "built-in converter"
    problem: str = ""  # kepubify is installed but failed (empty: all went to plan)

    def __str__(self) -> str:
        return f"{self.tool} ({self.problem})" if self.problem else self.tool


def already_kepub(book: EpubBook) -> bool:
    """True if the pages already carry Kobo's sentence spans: a KEPUB cleaned again."""
    return any(d.in_spine and d.tree.xpath("boolean(//*[@class='koboSpan'])") for d in book.docs)


def make_kepub(book: EpubBook, out: Path) -> Converted:
    """Write a KEPUB to out. Returns which converter was used (and why kepubify wasn't)."""
    book.use_xhtml()  # Kobo's KEPUB engine reads XHTML only
    point_at_cover_image(book)
    exe = shutil.which("kepubify")
    why = ""
    if exe and not already_kepub(book):  # kepubify would add its style block to every page again
        with tempfile.TemporaryDirectory() as td:
            fixed = Path(td) / "fixed.epub"
            target = Path(td) / "converted.kepub.epub"
            write_epub(book, fixed)
            # Kobo gives the first file cover treatment: kepubify's blank page protects chapter 1 from that.
            blank = ["--no-add-dummy-titlepage"] if starts_with_cover(book) else []
            try:
                r = subprocess.run(
                    [exe, "-o", str(target), *blank, str(fixed)], capture_output=True, text=True, timeout=600
                )
                if r.returncode == 0 and target.is_file():
                    part = scratch(out.parent)
                    try:  # copy next to out first, so out is never left half-written
                        shutil.copyfile(target, part)  # a new file: normal permissions, not kepubify's 0600
                        part.replace(out)
                    finally:
                        part.unlink(missing_ok=True)
                    return Converted("kepubify")
                why = f"kepubify failed: {(r.stderr or r.stdout).strip()[:200]}"
            except (OSError, subprocess.TimeoutExpired) as e:
                why = f"kepubify could not run: {e}"
    for d in book.docs:
        if d.in_spine:
            kepubify_tree(d.tree)
            d.dirty = True
    write_epub(book, out)
    return Converted("built-in converter", why)
