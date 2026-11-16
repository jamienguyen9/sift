"""Write the fixed EPUB safely and check the result."""

from __future__ import annotations

import os
import re
import zipfile
from pathlib import Path
from typing import Optional

from lxml import etree

from sift.common.errors import EpubError
from sift.common.filenames import fit, scratch
from sift.epub.book import EpubBook, xml_parser
from sift.epub.xmlutil import numeric_entities


def write_epub(book: EpubBook, out: Path) -> None:
    """Write mimetype first (stored, no extra field), then entries in original order."""
    tmp = scratch(out.parent)
    try:
        with zipfile.ZipFile(tmp, "w") as zf:
            mt = zipfile.ZipInfo("mimetype", date_time=(2000, 1, 1, 0, 0, 0))
            mt.compress_type = zipfile.ZIP_STORED
            zf.writestr(mt, b"application/epub+zip")
            dirty = book.dirty_docs()
            for info in book.infos:
                if info.filename == "mimetype":
                    continue
                zi = zipfile.ZipInfo(info.filename, date_time=info.date_time)
                zi.compress_type = (
                    zipfile.ZIP_STORED if info.compress_type == zipfile.ZIP_STORED else zipfile.ZIP_DEFLATED
                )
                zi.external_attr = info.external_attr
                zf.writestr(zi, book.entry_bytes(info.filename, dirty))
        problems = validate(tmp, {name for name in dirty if not book.writes_html(name)})
        if problems:
            raise EpubError("Validation failed: " + "; ".join(problems))
        tmp.replace(out)
    finally:
        tmp.unlink(missing_ok=True)


def validate(path: Path, changed: set[str]) -> list[str]:
    """Basic checks on a written EPUB; changed must parse as XML. Returns a list of problems."""
    out: list[str] = []
    with zipfile.ZipFile(path) as zf:
        first = zf.infolist()[0]
        if first.filename != "mimetype" or first.compress_type != zipfile.ZIP_STORED or first.extra:
            out.append("mimetype is not the first stored entry")
        if zf.read("mimetype") != b"application/epub+zip":
            out.append("bad mimetype content")
        if zf.testzip():
            out.append("CRC error")
        for name in changed:
            try:
                etree.fromstring(numeric_entities(zf.read(name)), xml_parser())
            except etree.XMLSyntaxError as e:
                out.append(f"{name}: {e}")
    return out


def output_path(src: Path, explicit: Optional[str], fmt: str) -> Path:
    """Output file name next to the source (never the source itself)."""
    stem = re.sub(r"(?i)(\.kepub)?\.epub$", "", src.name)
    p = Path(explicit).expanduser() if explicit else src.with_name(fit(stem, ".fixed.epub"))
    if explicit and (explicit.endswith(("/", "\\")) or p.is_dir()):  # -o a folder: default name inside it
        try:
            p.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            raise EpubError(f"Can't use the folder {p}: {e}") from None
        p = p / fit(stem, ".fixed.epub")
    if fmt == "kepub":
        p = p.with_name(fit(re.sub(r"(?i)(\.kepub)?\.epub$", "", p.name), ".kepub.epub"))
    same = p.resolve() == src.resolve() or (p.exists() and os.path.samefile(p, src))  # "B.EPUB" on macOS
    if same:
        raise EpubError("Refusing to overwrite the original file")
    return p
