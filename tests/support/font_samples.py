"""Tiny fonts built on the fly for the font tests (no system fonts needed). Glyphs: A V T o
Agrave; GPOS kerning: A V -80 (pair), T o -50 (class pair), Agrave V -200 (accented)."""

from __future__ import annotations

import io
from pathlib import Path
from typing import Optional

from fontTools.feaLib.builder import addOpenTypeFeaturesFromString
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.t2CharStringPen import T2CharStringPen
from fontTools.pens.ttGlyphPen import TTGlyphPen

GLYPHS = [".notdef", "space", "A", "V", "T", "o", "Agrave"]
CMAP = {0x20: "space", ord("A"): "A", ord("V"): "V", ord("T"): "T", ord("o"): "o", 0xC0: "Agrave"}
KERN_FEA = """
@LEFT = [T];
@RIGHT = [o];
feature kern {
    pos A V -80;
    pos Agrave V -200;
    pos @LEFT @RIGHT -50;
} kern;
"""


def _box(pen, width: int) -> None:
    pen.moveTo((50, 0))
    pen.lineTo((50, 700))
    pen.lineTo((width - 50, 700))
    pen.lineTo((width - 50, 0))
    pen.closePath()


def make_font(
    family: str = "Test Serif",
    style: str = "Regular",
    weight: int = 400,
    italic: bool = False,
    kern: bool = True,
    cff: bool = False,
    variable: bool = False,
    flavor: Optional[str] = None,
) -> bytes:
    """Build a small font and return its bytes."""
    fb = FontBuilder(1000, isTTF=not cff)
    fb.setupGlyphOrder(GLYPHS)
    fb.setupCharacterMap(CMAP)
    widths = {g: 600 for g in GLYPHS}
    widths["space"] = 250
    if cff:
        charstrings = {}
        for g in GLYPHS:
            pen = T2CharStringPen(widths[g], None)
            if g != "space":
                _box(pen, widths[g])
            charstrings[g] = pen.getCharString()
        fb.setupCFF(
            family.replace(" ", "") + "-" + style.replace(" ", ""), {"FullName": f"{family} {style}"}, charstrings, {}
        )
    else:
        glyphs = {}
        for g in GLYPHS:
            pen = TTGlyphPen(None)
            if g != "space":
                _box(pen, widths[g])
            glyphs[g] = pen.glyph()
        fb.setupGlyf(glyphs)
    fb.setupHorizontalMetrics({g: (widths[g], 50) for g in GLYPHS})
    fb.setupHorizontalHeader(ascent=800, descent=-200)
    fb.setupNameTable({"familyName": family, "styleName": style})
    fs = (1 if italic else 0) | (32 if weight >= 700 else 0) | (64 if not italic and weight < 700 else 0)
    fb.setupOS2(usWeightClass=weight, fsSelection=fs)
    fb.setupPost()
    fb.font["head"].macStyle = (1 if weight >= 700 else 0) | (2 if italic else 0)
    if variable:
        fb.setupFvar(axes=[("wght", 100, 400, 900, "Weight")], instances=[])
        fb.setupGvar({})
    if kern:
        addOpenTypeFeaturesFromString(fb.font, KERN_FEA)
    buf = io.BytesIO()
    fb.font.flavor = flavor
    fb.font.save(buf)
    return buf.getvalue()


def make_family(folder: Path, family: str = "Test Serif", **kw) -> list[Path]:
    """Write the four usual styles of a family to folder."""
    folder.mkdir(parents=True, exist_ok=True)
    out = []
    for style, weight, italic in (
        ("Regular", 400, False),
        ("Italic", 400, True),
        ("Bold", 700, False),
        ("Bold Italic", 700, True),
    ):
        p = folder / f"{family.replace(' ', '')}-{style.replace(' ', '')}.{'otf' if kw.get('cff') else 'ttf'}"
        p.write_bytes(make_font(family, style, weight, italic, **kw))
        out.append(p)
    return out
