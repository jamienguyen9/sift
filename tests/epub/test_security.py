"""Untrusted EPUBs must not be able to read local files or blow up memory through XML entities."""

from __future__ import annotations

import re
import zipfile
from pathlib import Path

from samples import CONTAINER, HEAD, TAIL
from sift.epub.book import EpubBook
from sift.epub.metadata import peek_metadata, read_metadata


def evil_epub(path, tmp_path, entity_decl, title_ref):
    """A book whose package file declares an entity and uses it in the title."""
    opf = f"""<?xml version="1.0"?>
<!DOCTYPE package [ {entity_decl} ]>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id">
<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:identifier id="id">x</dc:identifier>
<dc:title>{title_ref}</dc:title><dc:language>en</dc:language></metadata>
<manifest><item id="c1" href="ch1.xhtml" media-type="application/xhtml+xml"/></manifest>
<spine><itemref idref="c1"/></spine></package>"""
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr(zipfile.ZipInfo("mimetype"), "application/epub+zip")
        zf.writestr("META-INF/container.xml", CONTAINER)
        zf.writestr("OEBPS/content.opf", opf)
        zf.writestr("OEBPS/ch1.xhtml", HEAD + "<p>Hello.</p>" + TAIL)
    return path


def test_external_entity_cannot_read_local_files(tmp_path):
    secret = tmp_path / "secret.txt"
    secret.write_text("TOP-SECRET")
    path = evil_epub(tmp_path / "x.epub", tmp_path, f'<!ENTITY xxe SYSTEM "file://{secret}">', "&xxe;")
    book = EpubBook(path)
    book.load("en")
    seen = [p.text for p in book.paragraphs()] + [read_metadata(book).title, peek_metadata(path).title]
    assert not any("TOP-SECRET" in s for s in seen)


def test_entity_bomb_is_defused(tmp_path):
    decl = '<!ENTITY a "aaaaaaaaaa">' + "".join(
        f'<!ENTITY {chr(98 + k)} "{("&" + chr(97 + k) + ";") * 10}">' for k in range(8)
    )  # "&i;" would expand to 10^9 characters
    path = evil_epub(tmp_path / "bomb.epub", tmp_path, decl, "&i;")
    book = EpubBook(path)  # unknown entities are read as plain text, so nothing expands
    assert read_metadata(book).title == "&i;"
    assert peek_metadata(path).title == "&i;"


SRC = Path(__file__).resolve().parents[2] / "src" / "sift"


def test_every_xml_parse_uses_the_safe_parser():
    """Rule 9 in CLAUDE.md: etree.fromstring / parse / XML must get xml_parser()."""
    calls = re.compile(r"etree\.(?:fromstring|parse|XML|iterparse)\((.*)")
    unsafe = [
        f"{f.relative_to(SRC)}:{n}"
        for f in SRC.rglob("*.py")
        for n, line in enumerate(f.read_text("utf-8").splitlines(), 1)
        if (m := calls.search(line)) and "parser" not in m.group(1)
    ]
    assert unsafe == []


def test_no_hard_coded_colours_in_the_ui():
    """Rule 11: colours come from the theme (CSS variables or tui.theme.style)."""
    named = r"(?:red|green|yellow|blue|cyan|magenta|white|black|grey\d*|#[0-9a-fA-F]{3,6})"
    rx = re.compile(r"""style=["'][^"']*\b""" + named + r"""\b|["'](?:bold |italic )?""" + named + r"""["']\)""")
    found = [
        f"{f.name}:{n}"
        for f in (SRC / "tui").glob("*.py")
        if f.name != "theme.py"  # the themes themselves
        for n, line in enumerate(f.read_text("utf-8").splitlines(), 1)
        if rx.search(line)
    ]
    assert found == []
