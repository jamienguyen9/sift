"""Font families for a Kobo: read and group them, pick Regular/Italic/Bold/Bold Italic, make
variable fonts static, and apply the Kobo fix: a `kern` table (KEPUB ignores GPOS kerning),
digits spelled out in names, and a "KF" prefix so a fixed font never replaces an original."""

from __future__ import annotations

import io
import logging
import os
import re
import zipfile
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from fontTools.ttLib import TTFont, newTable
from fontTools.ttLib.tables._k_e_r_n import KernTable_format_0
from fontTools.varLib import instancer

from sift.common.filenames import scratch
from sift.device.reader import Reader
from sift.epub.book import ZIP_ERRORS

logging.getLogger("fontTools").setLevel(logging.CRITICAL)  # its warnings would draw over the UI

FONT_EXTS = (".ttf", ".otf", ".woff", ".woff2")
SLOTS = {  # Kobo style name: (italic, target weight)
    "Regular": (False, 400),
    "Italic": (True, 400),
    "Bold": (False, 700),
    "BoldItalic": (True, 700),
}
MAX_KERN_PAIRS = 10_000  # an old-style kern subtable holds at most ~10,900 pairs
MAX_FONT_BYTES = 30_000_000  # skip absurd files (and zip bombs)
DIGITS = "Zero One Two Three Four Five Six Seven Eight Nine".split()
# Kerning pairs kept first when not all fit: plain letters and punctuation, then accented Latin.
TIERS = [set(range(0x20, 0x7F)) | set(range(0x2010, 0x2027)), set(range(0xA0, 0x250))]


class FontError(ValueError):
    """A font that can't be read or prepared, with a message for the user."""


@dataclass
class FontFace:
    """One font file (or one file inside a zip)."""

    source: str  # path, or "Download.zip/static/Lora-Bold.ttf"
    data: bytes
    family: str
    subfamily: str
    weight: int
    italic: bool
    axes: dict[str, tuple[float, float, float]] = field(default_factory=dict)  # tag: (min, default, max)
    kerning: str = "none"  # "kern table", "GPOS" or "none"

    @property
    def variable(self) -> bool:
        return bool(self.axes)


@dataclass
class FontFamily:
    """All faces found for one family name."""

    name: str
    faces: list[FontFace]

    def pick(self) -> dict[str, FontFace]:
        """The face to use for each Kobo style (missing styles are left out)."""
        chosen = {}
        for slot, (italic, weight) in SLOTS.items():
            static = [f for f in self.faces if not f.variable and f.italic == italic]
            if weight == 700:
                static = [f for f in static if f.weight >= 600]  # never pass Regular off as Bold
            else:
                static = [f for f in static if f.weight < 600]
            if static:
                chosen[slot] = min(static, key=lambda f: (abs(f.weight - weight), f.source))
                continue
            var = [f for f in self.faces if f.variable and (f.italic == italic or "ital" in f.axes)]
            if var and (weight == 400 or "wght" in var[0].axes):
                chosen[slot] = var[0]
        return chosen

    @property
    def kerning(self) -> str:
        kinds = {f.kerning for f in self.faces}
        return "kern table" if kinds == {"kern table"} else "GPOS" if "GPOS" in kinds else "none"

    def notes(self) -> list[str]:
        """Things worth knowing before installing this family on a Kobo."""
        out = []
        missing = [s for s in SLOTS if s not in self.pick()]
        if missing:
            out.append(f"no {', '.join(missing)} (the Kobo will fake those styles)")
        if any(f.variable for f in self.faces):
            out.append("variable font: made into four static files")
        if re.search(r"\d", self.name):
            out.append("number in the name: Kobo hides such fonts (the Kobo fix spells it out)")
        if self.kerning == "GPOS":
            out.append("modern kerning only: KEPUB books ignore it (the Kobo fix adds a kern table)")
        return out


# Reading


def _faces_from(name: str, data: bytes) -> list[FontFace]:
    """Read one font file. Raises FontError for anything that isn't a usable font."""
    if len(data) > MAX_FONT_BYTES:
        raise FontError(f"{name}: too big for a font")
    try:
        return _read_face(name, data)
    except FontError:
        raise
    except Exception as e:  # fontTools raises many kinds of errors for damaged fonts
        if "brotli" in str(e).lower():
            raise FontError(f"{name}: .woff2 fonts need the brotli package") from None
        raise FontError(f"{name}: not a font file ({e})") from None


def _read_face(name: str, data: bytes) -> list[FontFace]:
    """The work of _faces_from, without the error handling."""
    font = TTFont(io.BytesIO(data), lazy=False)
    names = font["name"]
    family = (names.getBestFamilyName() or "").strip()
    if not family:
        raise FontError(f"{name}: the font has no family name")
    sub = (names.getBestSubFamilyName() or "Regular").strip()
    os2 = font["OS/2"] if "OS/2" in font else None
    weight = os2.usWeightClass if os2 is not None else (700 if "bold" in sub.lower() else 400)
    italic = bool(os2.fsSelection & 1) if os2 is not None else False
    italic = italic or bool(font["head"].macStyle & 2) or bool(re.search(r"italic|oblique", sub + " " + name, re.I))
    axes = {a.axisTag: (a.minValue, a.defaultValue, a.maxValue) for a in font["fvar"].axes} if "fvar" in font else {}
    if "kern" in font:
        kerning = "kern table"
    elif "GPOS" in font and _kern_lookups(font):
        kerning = "GPOS"
    else:
        kerning = "none"
    if font.flavor:  # woff / woff2: store as a plain font
        font.flavor = None
        buf = io.BytesIO()
        font.save(buf)
        data = buf.getvalue()
    return [FontFace(name, data, family, sub, weight, italic, axes, kerning)]


def read_fonts(paths: list[Path]) -> tuple[list[FontFamily], list[str]]:
    """Font families in these files, folders and .zip downloads. Returns (families, problems)."""
    faces: list[FontFace] = []
    problems: list[str] = []

    def add(name: str, data: bytes) -> None:
        try:
            faces.extend(_faces_from(name, data))
        except FontError as e:
            problems.append(str(e))

    files: list[Path] = []
    for p in paths:
        if p.is_dir():
            files += sorted(f for f in p.rglob("*") if f.is_file() and not f.name.startswith("."))
        else:
            files.append(p)
    for f in files:
        suffix = f.suffix.lower()
        if suffix in FONT_EXTS:
            try:
                add(f.name, f.read_bytes())
            except OSError as e:
                problems.append(f"{f.name}: can't read it ({e})")
        elif suffix == ".zip":
            try:
                with zipfile.ZipFile(f) as zf:
                    for info in zf.infolist():
                        inner = info.filename
                        if (
                            inner.lower().endswith(FONT_EXTS)
                            and not inner.startswith("__MACOSX")
                            and not Path(inner).name.startswith(".")
                        ):
                            if info.file_size > MAX_FONT_BYTES:
                                problems.append(f"{f.name}/{inner}: too big for a font")
                                continue
                            add(f"{f.name}/{inner}", zf.read(info))
            except (OSError, *ZIP_ERRORS) as e:
                problems.append(f"{f.name}: not a valid zip file ({e})")
        elif f.suffix.lower() in (".ttc", ".otc"):
            problems.append(f"{f.name}: font collections aren't supported; use the separate .ttf files")
    groups: dict[str, list[FontFace]] = defaultdict(list)
    for face in faces:
        groups[face.family].append(face)
    families = [FontFamily(name, fs) for name, fs in sorted(groups.items(), key=lambda kv: kv[0].casefold())]
    return families, problems


# Kerning


def _kern_lookups(font: TTFont) -> list:
    """GPOS pair-positioning lookups used by the 'kern' feature."""
    gpos = font["GPOS"].table
    if not gpos.FeatureList or not gpos.LookupList:
        return []
    indexes = sorted(
        {i for rec in gpos.FeatureList.FeatureRecord if rec.FeatureTag == "kern" for i in rec.Feature.LookupListIndex}
    )
    return [gpos.LookupList.Lookup[i] for i in indexes]


def _pair_subtables(lookup):
    for st in lookup.SubTable:
        if lookup.LookupType == 9:  # extension wrapper
            if st.ExtensionLookupType != 2:
                continue
            st = st.ExtSubTable
        elif lookup.LookupType != 2:
            continue
        yield st


def gpos_kerning(font: TTFont) -> dict[tuple[str, str], int]:
    """Horizontal kerning pairs from GPOS, for glyphs that stand for characters."""
    encoded = set(font.getBestCmap().values())
    pairs: dict[tuple[str, str], int] = {}
    for lookup in _kern_lookups(font):
        for st in _pair_subtables(lookup):
            if st.Format == 1:
                for first, pair_set in zip(st.Coverage.glyphs, st.PairSet):
                    if first not in encoded:
                        continue
                    for rec in pair_set.PairValueRecord:
                        value = getattr(rec.Value1, "XAdvance", 0) if rec.Value1 else 0
                        if value and rec.SecondGlyph in encoded:
                            pairs.setdefault((first, rec.SecondGlyph), value)
            elif st.Format == 2:
                class1: dict[int, list[str]] = defaultdict(list)
                for g in st.Coverage.glyphs:
                    if g in encoded:
                        class1[st.ClassDef1.classDefs.get(g, 0)].append(g)
                class2: dict[int, list[str]] = defaultdict(list)
                for g, c in st.ClassDef2.classDefs.items():
                    if g in encoded:
                        class2[c].append(g)
                for c1, rec1 in enumerate(st.Class1Record):
                    for c2, rec2 in enumerate(rec1.Class2Record):
                        value = getattr(rec2.Value1, "XAdvance", 0) if rec2.Value1 else 0
                        if not value or c2 == 0:  # class 0 = every other glyph: never kerned
                            continue
                        for left in class1.get(c1, ()):
                            for right in class2.get(c2, ()):
                                pairs.setdefault((left, right), value)
    return pairs


def add_kern_table(font: TTFont) -> int:
    """Add an old-style kern table built from GPOS kerning. Returns the number of pairs."""
    if "kern" in font or "GPOS" not in font:
        return 0
    pairs = gpos_kerning(font)
    if not pairs:
        return 0
    if len(pairs) > MAX_KERN_PAIRS:  # keep the pairs readers see most, strongest first
        tier: dict[str, int] = {}
        for cp, glyph in font.getBestCmap().items():
            level = next((k for k, chars in enumerate(TIERS) if cp in chars), len(TIERS))
            tier[glyph] = min(level, tier.get(glyph, level))
        rank = lambda kv: (max(tier.get(kv[0][0], 9), tier.get(kv[0][1], 9)), -abs(kv[1]))  # noqa: E731
        pairs = dict(sorted(pairs.items(), key=rank)[:MAX_KERN_PAIRS])
    sub = KernTable_format_0()
    sub.version, sub.format, sub.coverage, sub.tupleIndex = 0, 0, 1, 0  # horizontal kerning
    sub.kernTable = pairs
    kern = newTable("kern")
    kern.version, kern.kernTables = 0, [sub]
    font["kern"] = kern
    return len(pairs)


# Names


def kobo_family_name(name: str, kobo_fix: bool) -> str:
    """'Source Serif 4' -> 'KF Source Serif Four' with the Kobo fix (no digits, KF prefix)."""
    if not kobo_fix:
        return name
    spelled = re.sub(r"\d", lambda m: " " + DIGITS[int(m.group())] + " ", name)
    return "KF " + " ".join(spelled.split())


def set_style_names(font: TTFont, family: str, slot: str) -> None:
    """Give a font the family and style names, weight and flags of one Kobo style."""
    italic, weight = SLOTS[slot]
    style = {"BoldItalic": "Bold Italic"}.get(slot, slot)
    postscript = re.sub(r"[^A-Za-z0-9-]", "", f"{family}-{slot}")[:63]
    names = font["name"]
    for name_id in (1, 2, 3, 4, 6, 16, 17, 21, 22):
        names.removeNames(nameID=name_id)
    for name_id, value in ((1, family), (2, style), (3, postscript), (4, f"{family} {style}"), (6, postscript)):
        names.setName(value, name_id, 3, 1, 0x409)  # Windows, English
        names.setName(value, name_id, 1, 0, 0)  # Mac, English
    if "OS/2" in font:
        os2 = font["OS/2"]
        os2.usWeightClass = weight
        os2.fsSelection = (os2.fsSelection & ~0b1100001) | (1 if italic else 0) | (32 if weight >= 700 else 0)
        if not italic and weight < 700:
            os2.fsSelection |= 64  # REGULAR
    font["head"].macStyle = (1 if weight >= 700 else 0) | (2 if italic else 0)
    if "CFF " in font:  # OpenType/CFF fonts repeat the names inside the CFF table
        cff = font["CFF "].cff
        cff.fontNames = [postscript]
        top = cff.topDictIndex[0]
        top.FamilyName, top.FullName = family, f"{family} {style}"


# Preparing files for the Kobo


@dataclass
class PreparedFamily:
    """Files ready to copy into the Kobo's fonts folder."""

    name: str  # family name the Kobo will show
    files: dict[str, bytes]  # file name: font data
    notes: list[str]


def _static_instance(face: FontFace, italic: bool, weight: int) -> TTFont:
    """A variable font pinned to one weight (and upright or italic)."""
    font = TTFont(io.BytesIO(face.data))
    location = {}
    for tag, (low, default, high) in face.axes.items():
        if tag == "wght":
            location[tag] = max(low, min(high, weight))
        elif tag == "ital":
            location[tag] = 1 if italic else 0
        else:
            location[tag] = default  # optical size, width...: the designer's default
    return instancer.instantiateVariableFont(font, location)


def prepare(family: FontFamily, kobo_fix: bool = True) -> PreparedFamily:
    """Make the four Kobo files for a family. Raises FontError if nothing usable is left."""
    picked = family.pick()
    if not picked:
        raise FontError(f"{family.name}: no Regular, Italic, Bold or Bold Italic style found")
    name = kobo_family_name(family.name, kobo_fix)
    stem = re.sub(r"[^A-Za-z0-9_-]", "", name) or "Font"  # the name comes from the font file: no "../"
    files, notes, kerned = {}, [], 0
    for slot, face in picked.items():
        italic, weight = SLOTS[slot]
        try:
            if not face.variable and not kobo_fix:  # nothing to change: copy the file as it is
                ext = Path(face.source).suffix.lower()
                files[f"{stem}-{slot}{ext if ext in ('.ttf', '.otf') else '.ttf'}"] = face.data
                continue
            font = _static_instance(face, italic, weight) if face.variable else TTFont(io.BytesIO(face.data))
            renamed = face.variable or name != family.name
            if kobo_fix:
                kerned = max(kerned, add_kern_table(font))
            if renamed or kobo_fix:
                set_style_names(font, name, slot)
            buf = io.BytesIO()
            font.save(buf)
        except FontError:
            raise
        except Exception as e:  # fontTools raises many kinds of errors for odd fonts
            raise FontError(f"{face.source}: could not prepare {slot} ({e})") from None
        ext = ".otf" if "CFF " in font or "CFF2" in font else ".ttf"
        files[f"{stem}-{slot}{ext}"] = buf.getvalue()
    if kerned:
        notes.append(f"added a kern table ({kerned} pairs) so KEPUB books are kerned")
    missing = [s for s in SLOTS if s not in picked]
    if missing:
        notes.append(f"no {', '.join(missing)} in this family")
    return PreparedFamily(name, files, notes)


def family_of(data: bytes) -> Optional[str]:
    """Family name of a font file, or None if it can't be read (used for fonts on the Kobo)."""
    try:
        return TTFont(io.BytesIO(data), lazy=True)["name"].getBestFamilyName()
    except Exception:
        return None


# On the Kobo

KOBO_FONTS_DIR = "fonts"  # at the root of the Kobo drive; no subfolders


@dataclass
class DeviceFamily:
    """A font family installed on the Kobo."""

    name: str
    files: list[Path]

    @property
    def size(self) -> int:
        return sum(f.stat().st_size for f in self.files if f.exists())


def device_fonts(kobo: Reader) -> list[DeviceFamily]:
    """Font families in the Kobo's fonts folder."""
    folder = kobo.root / KOBO_FONTS_DIR
    groups: dict[str, list[Path]] = defaultdict(list)
    try:
        entries = sorted(folder.iterdir()) if folder.is_dir() else []
    except OSError:
        entries = []  # Kobo unplugged meanwhile
    for f in entries:
        if f.suffix.lower() in (".ttf", ".otf") and not f.name.startswith("."):
            try:
                family = family_of(f.read_bytes()) if f.is_file() else None
            except OSError:
                continue
            groups[family or f.stem.split("-")[0]].append(f)
    return [DeviceFamily(name, files) for name, files in sorted(groups.items(), key=lambda kv: kv[0].casefold())]


def install(kobo: Reader, prepared: PreparedFamily) -> tuple[list[Path], bool]:
    """Copy a prepared family to the Kobo. Returns (files written, older version replaced).
    Old files of the family go first; each file is written to a temp name, then renamed."""
    folder = kobo.root / KOBO_FONTS_DIR
    folder.mkdir(exist_ok=True)
    old = next((d for d in device_fonts(kobo) if d.name == prepared.name), None)
    replaced = old is not None or any((folder / n).exists() for n in prepared.files)
    for f in old.files if old else []:
        if f.name not in prepared.files:
            f.unlink(missing_ok=True)
    written = []
    for name, data in prepared.files.items():
        dest, part = folder / name, scratch(folder, ".part")
        try:
            part.write_bytes(data)
            os.replace(part, dest)
        finally:
            part.unlink(missing_ok=True)
        written.append(dest)
    if hasattr(os, "sync"):
        os.sync()
    return written, replaced


def remove(family: DeviceFamily) -> int:
    """Delete a family's files from the Kobo. Returns how many were removed."""
    for f in family.files:
        f.unlink(missing_ok=True)
    if hasattr(os, "sync"):
        os.sync()
    return len(family.files)
