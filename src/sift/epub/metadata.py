"""Read and edit book metadata (title, authors, series, cover...) in the .opf, EPUB 2 or 3.
Only the BookMeta fields are touched; everything else is left exactly as it was."""

from __future__ import annotations

import posixpath
import re
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional
from urllib.parse import unquote

from lxml import etree

from sift.common.constants import MAX_PACKAGE
from sift.common.textutil import NOT_XML, normalize_lang
from sift.epub.book import ZIP_ERRORS, EpubBook, xml_parser
from sift.epub.xmlutil import numeric_entities

OPF = "{http://www.idpf.org/2007/opf}"
DC = "{http://purl.org/dc/elements/1.1/}"
XLINK_HREF = "{http://www.w3.org/1999/xlink}href"
IMAGE_TYPES = {
    b"\xff\xd8\xff": ("image/jpeg", ".jpg"),
    b"\x89PNG": ("image/png", ".png"),
    b"GIF8": ("image/gif", ".gif"),
}
DATE_RX = re.compile(r"^\d{4}(-\d{2}(-\d{2}(T\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:\d{2})?)?)?)?$")
LANG_RX = re.compile(r"^[a-z]{2,3}(-[A-Za-z0-9]{2,8})*$")  # en, en-US, zh-Hant-TW
AUTHOR_SEP = " & "
ONE_LINE = {"title", "series", "series_index", "language", "publisher", "date"}


def clean_value(key: str, value: str) -> str:
    """Drop characters XML can't store (pasted control codes); one-line fields lose line breaks."""
    value = NOT_XML.sub("", value)
    return " ".join(value.split()) if key in ONE_LINE else value


class MetadataError(ValueError):
    """An invalid metadata value, with a message for the user."""


@dataclass
class BookMeta:
    """The editable metadata of one book."""

    title: str = ""
    authors: list[str] = field(default_factory=list)
    series: str = ""
    series_index: str = ""
    language: str = ""
    publisher: str = ""
    date: str = ""
    description: str = ""
    subjects: list[str] = field(default_factory=list)
    identifier: str = ""  # shown only
    cover: str = ""  # current cover file inside the book, shown only
    new_cover: Optional[Path] = None  # image file to use as the new cover
    cover_data: Optional[bytes] = None  # or these image bytes, if they differ (a cleaned copy's cover, --update)


# Reading


def _metadata(book: EpubBook) -> etree._Element:
    root = book.opf_doc().tree.getroot()
    md = root.find(f"{OPF}metadata")
    if md is None:
        md = etree.Element(f"{OPF}metadata")
        root.insert(0, md)
    return md


def _text(el: Optional[etree._Element]) -> str:
    return (el.text or "").strip() if el is not None else ""


def _refines(md: etree._Element, el: etree._Element) -> list[etree._Element]:
    """EPUB 3 <meta refines="#id"> elements that describe el."""
    el_id = el.get("id")
    return [m for m in md.findall(f"{OPF}meta") if el_id and m.get("refines") == f"#{el_id}"]


def _is_author(md: etree._Element, creator: etree._Element) -> bool:
    """True unless the creator has a role other than author (illustrator, translator...)."""
    role = creator.get(f"{OPF}role") or next(
        (_text(m) for m in _refines(md, creator) if m.get("property") == "role"), ""
    )
    return role in ("", "aut")


def _legacy_meta(md: etree._Element, name: str) -> Optional[etree._Element]:
    """EPUB 2 style <meta name="..." content="...">."""
    return next((m for m in md.findall(f"{OPF}meta") if m.get("name") == name), None)


def cover_item(book: EpubBook) -> Optional[etree._Element]:
    """The manifest <item> of the cover image, if the book declares one."""
    root = book.opf_doc().tree.getroot()
    manifest = root.find(f"{OPF}manifest")
    if manifest is None:
        return None
    items = manifest.findall(f"{OPF}item")
    for it in items:
        if "cover-image" in (it.get("properties") or "").split():
            return it
    meta = _legacy_meta(_metadata(book), "cover")
    if meta is not None:
        return next((it for it in items if it.get("id") == meta.get("content")), None)
    return None


def point_at_cover_image(book: EpubBook) -> None:
    """kepubify marks what <meta name="cover"> names, else id="cover", as the cover: keep that the image."""
    item = cover_item(book)
    if item is None or not item.get("id") or not (item.get("media-type") or "").startswith("image/"):
        return
    md = _metadata(book)
    meta = _legacy_meta(md, "cover")
    if meta is None:
        meta = etree.SubElement(md, f"{OPF}meta", name="cover")
    if meta.get("content") != item.get("id"):
        meta.set("content", item.get("id"))
        book.opf_doc().dirty = True


def _full_path(book: EpubBook, href: str) -> str:
    """Manifest href (relative to the .opf) -> path inside the ZIP."""
    return posixpath.normpath(posixpath.join(posixpath.dirname(book.opf_path), unquote(href)))


def _read_fields(root: etree._Element) -> BookMeta:
    """Metadata from a parsed package file (everything except the cover path)."""
    md = root.find(f"{OPF}metadata")
    if md is None:
        return BookMeta()
    meta = BookMeta(
        title=_text(md.find(f"{DC}title")),
        authors=[_text(c) for c in md.findall(f"{DC}creator") if _text(c) and _is_author(md, c)],
        language=_text(md.find(f"{DC}language")),
        publisher=_text(md.find(f"{DC}publisher")),
        date=_text(md.find(f"{DC}date")),
        description=_text(md.find(f"{DC}description")),
        subjects=[_text(s) for s in md.findall(f"{DC}subject") if _text(s)],
    )
    uid = root.get("unique-identifier")
    ident = next((i for i in md.findall(f"{DC}identifier") if i.get("id") == uid), md.find(f"{DC}identifier"))
    meta.identifier = _text(ident)
    collection = next((m for m in md.findall(f"{OPF}meta") if m.get("property") == "belongs-to-collection"), None)
    if collection is not None:
        meta.series = _text(collection)
        meta.series_index = next(
            (_text(m) for m in _refines(md, collection) if m.get("property") == "group-position"), ""
        )
    else:
        series, index = _legacy_meta(md, "calibre:series"), _legacy_meta(md, "calibre:series_index")
        meta.series = (series.get("content") or "").strip() if series is not None else ""
        meta.series_index = (index.get("content") or "").strip() if index is not None else ""
    return meta


def read_metadata(book: EpubBook) -> BookMeta:
    """Current metadata of the book."""
    _metadata(book)  # make sure a <metadata> element exists
    meta = _read_fields(book.opf_doc().tree.getroot())
    item = cover_item(book)
    if item is not None:
        meta.cover = _full_path(book, item.get("href", ""))
    return meta


_PEEK_CACHE: dict[tuple[str, int, int], BookMeta] = {}


class _TooBig(Exception):
    """A package file far bigger than any real one (a ZIP bomb in the library or on the Kobo)."""


def _read_small(zf: zipfile.ZipFile, name: str) -> bytes:
    """One entry's bytes, refused above MAX_PACKAGE before anything is decompressed."""
    if zf.getinfo(name).file_size > MAX_PACKAGE:  # zipfile never returns more than this size
        raise _TooBig(name)
    return zf.read(name)


def peek_metadata(path: Path) -> Optional[BookMeta]:
    """Title, authors and series from the .opf alone (None if unreadable or absurdly big).
    Fast enough for big libraries; cached until the file changes."""
    try:
        st = path.stat()
        key = (str(path), st.st_mtime_ns, st.st_size)
        if key not in _PEEK_CACHE:
            with zipfile.ZipFile(path) as zf:
                container = etree.fromstring(_read_small(zf, "META-INF/container.xml"), xml_parser())
                rootfile = container.find(".//{*}rootfile")
                raw = _read_small(zf, rootfile.get("full-path"))
                root = etree.fromstring(numeric_entities(raw), xml_parser())
            _PEEK_CACHE[key] = _read_fields(root)
        return _PEEK_CACHE[key]
    except (OSError, KeyError, AttributeError, TypeError, _TooBig, etree.XMLSyntaxError, *ZIP_ERRORS):
        return None


def series_label(meta: BookMeta) -> str:
    """'Saga #2', 'Saga' or ''."""
    if not meta.series:
        return ""
    return f"{meta.series} #{meta.series_index}" if meta.series_index else meta.series


# Scraper leftovers in titles and authors

# Website names and phrases that scrapers glue onto book titles
SITE_RX = re.compile(
    r"(?i)(?:light\s*novel\s*(?:world|pub|cave|heaven|bastion)|novel\s*(?:full|bin|fire|hall|updates|hi|usb|next)|"
    r"lnworld|web\s*novel|wuxia\s*world|royal\s*road|scribble\s*hub|read\s*light\s*novel|freewebnovel|"
    r"box\s*novel|mtl\s*novel|wattpad|fanfiction\.net|archive of our own|\bao3\b|"
    r"\.(?:com|net|org|io|co)\b|\bread(?:\s+free)?\s+online\b|\bonline\s+free\b|^\s*chapter\s+list\s*$)"
)
# Words scrapers add to a title: "Shadow Slave Novel Chapters"
TITLE_TAIL_RX = re.compile(
    r"(?i)(?:\s+(?:novel\s+|all\s+)?chapters?|\s*[\[(](?:web\s*novel|light\s*novel|wn|ln)[\])])+\s*$"
)
TITLE_SEP_RX = re.compile(r"(\s+[-|\u2013\u2014]\s+|\s*\|\s*)")  # " | ", " - " (dash first in [...])
PLACEHOLDER_AUTHOR_RX = re.compile(r"(?i)^\W*(?:unknown(?:\s+author)?|n/?a|none|author|anonymous author)\W*$")
# Who made the file, not who wrote the book: 'ePub created by Goldenagato', 'Scanned by X'.
PRODUCER_RX = re.compile(
    r"(?i)^\W*(?:e-?(?:pub|book)\s+(?:created|made|compiled|converted|formatted)\s+by"
    r"|(?:converted|scanned|uploaded|ripped|formatted)\s+(?:to\s+e-?(?:pub|book)\s+)?by)\b"
)


def clean_title(title: str) -> str:
    """'Shadow Slave Novel Chapters | Light Novel World' -> 'Shadow Slave'. Unchanged if nothing to remove."""
    parts = TITLE_SEP_RX.split(title.strip())  # [text, sep, text, sep, text...]
    keep = [parts[0]]
    for sep, part in zip(parts[1::2], parts[2::2]):
        if not SITE_RX.search(part):
            keep += [sep, part]
    if SITE_RX.search(keep[0]) and len(keep) > 2:  # site name first: "NovelFull - Title"
        keep = keep[2:]
    text = re.sub(r"(?i)^read\s+(.+?)\s+online(?:\s+free)?$", r"\1", "".join(keep).strip())
    text = TITLE_TAIL_RX.sub("", text).strip()
    return text if text and not SITE_RX.fullmatch(text) else title.strip()


def is_placeholder_author(name: str) -> bool:
    """True for '<unknown>', 'Unknown Author', 'N/A', a website name or 'ePub created by X' instead of a person."""
    name = name.strip()
    return not name or bool(PLACEHOLDER_AUTHOR_RX.match(name) or SITE_RX.search(name) or PRODUCER_RX.match(name))


# Checking


def image_type(data: bytes) -> tuple[str, str]:
    """(media type, extension) of a JPEG, PNG or GIF. Raises MetadataError otherwise."""
    for magic, kind in IMAGE_TYPES.items():
        if data.startswith(magic):
            return kind
    raise MetadataError("The cover must be a JPEG, PNG or GIF image.")


def real_date(text: str) -> bool:
    """True for 2024, 2024-05 or 2024-05-31 (with an optional time) naming a real date."""
    if not DATE_RX.match(text):
        return False
    year, month, day = ([int(p) for p in text[:10].split("-")] + [1, 1])[:3]
    try:
        datetime(year, month, day)
    except ValueError:  # month 13, February 30...
        return False
    return True


def validate(meta: BookMeta, old: Optional[BookMeta] = None) -> None:
    """Raise MetadataError if a value can't be saved.
    Values unchanged from old are not checked, so odd existing dates never block a save."""
    same = lambda name: old is not None and getattr(meta, name) == getattr(old, name)  # noqa: E731
    if not meta.title.strip():
        raise MetadataError("The title can't be empty.")
    if not same("language") and not LANG_RX.match(normalize_lang(meta.language)):
        raise MetadataError("Language must be a code like en, en-US or fr.")
    if meta.series_index.strip() and not same("series_index"):
        try:
            number = float(meta.series_index)
        except ValueError:
            number = -1.0
        if not 0 <= number < 1e6:  # also catches nan and inf
            raise MetadataError("Series number must be a number, like 3 or 2.5.")
    if meta.date.strip() and not same("date") and not real_date(meta.date.strip()):
        raise MetadataError("Date must look like 2024, 2024-05 or 2024-05-31.")
    if meta.new_cover is not None:
        if not meta.new_cover.is_file():
            raise MetadataError(f"Cover image not found: {meta.new_cover}")
        image_type(meta.new_cover.read_bytes()[:8])
    if meta.cover_data is not None:
        image_type(meta.cover_data[:8])


# Writing


def _new_id(root: etree._Element, base: str) -> str:
    """An id not used anywhere in the package file."""
    used = {e.get("id") for e in root.iter() if isinstance(e.tag, str)}
    n, candidate = 1, base
    while candidate in used:
        n += 1
        candidate = f"{base}{n}"
    return candidate


def _set_single(md: etree._Element, tag: str, value: str, after: Optional[etree._Element] = None) -> None:
    """Set the first <dc:tag> (creating it), or remove them all if value is empty."""
    els = md.findall(f"{DC}{tag}")
    if not value:
        for el in els:
            md.remove(el)
        return
    if els:
        els[0].text = value
        return
    el = etree.Element(f"{DC}{tag}")
    el.text = value
    md.insert(md.index(after) + 1 if after is not None else len(md), el)


def _set_authors(md: etree._Element, root: etree._Element, authors: list[str], epub3: bool) -> None:
    old = [c for c in md.findall(f"{DC}creator") if _is_author(md, c)]
    pos = md.index(old[0]) if old else len(md)
    for c in old:
        for m in _refines(md, c):
            md.remove(m)
        md.remove(c)
    for k, name in enumerate(authors):
        el = etree.Element(f"{DC}creator")
        el.text = name
        if epub3:
            el.set("id", _new_id(root, "creator"))
            md.insert(pos + k, el)
            for prop, value in (("role", "aut"), ("file-as", name)):
                m = etree.SubElement(md, f"{OPF}meta", refines=f"#{el.get('id')}", property=prop)
                if prop == "role":
                    m.set("scheme", "marc:relators")
                m.text = value
        else:
            el.set(f"{OPF}role", "aut")
            el.set(f"{OPF}file-as", name)
            md.insert(pos + k, el)


def _set_series(md: etree._Element, root: etree._Element, series: str, index: str, epub3: bool) -> None:
    for m in list(md.findall(f"{OPF}meta")):
        if m.get("name") in ("calibre:series", "calibre:series_index"):
            md.remove(m)
        elif m.get("property") == "belongs-to-collection":
            for r in _refines(md, m):
                md.remove(r)
            md.remove(m)
    if not series:
        return
    etree.SubElement(md, f"{OPF}meta", name="calibre:series", content=series)
    if index:
        etree.SubElement(md, f"{OPF}meta", name="calibre:series_index", content=index)
    if epub3:
        col = etree.SubElement(md, f"{OPF}meta", property="belongs-to-collection", id=_new_id(root, "series"))
        col.text = series
        etree.SubElement(md, f"{OPF}meta", refines=f"#{col.get('id')}", property="collection-type").text = "series"
        if index:
            etree.SubElement(md, f"{OPF}meta", refines=f"#{col.get('id')}", property="group-position").text = index


def _touch_modified(md: etree._Element) -> None:
    """EPUB 3 requires dcterms:modified; set it to now."""
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    m = next((m for m in md.findall(f"{OPF}meta") if m.get("property") == "dcterms:modified"), None)
    if m is None:
        m = etree.SubElement(md, f"{OPF}meta", property="dcterms:modified")
    m.text = now


def _update_toc(book: EpubBook, title: Optional[str] = None, lang: Optional[str] = None) -> None:
    """Keep toc.ncx (its <docTitle> and xml:lang) in step with the package file."""
    manifest = book.opf_doc().tree.getroot().find(f"{OPF}manifest")
    for it in manifest.findall(f"{OPF}item") if manifest is not None else []:
        if it.get("media-type") == "application/x-dtbncx+xml":
            path = _full_path(book, it.get("href", ""))
            if path not in book.data:
                continue
            doc = book.get_doc(path)
            root = doc.tree.getroot()
            xml_lang = "{http://www.w3.org/XML/1998/namespace}lang"
            if lang and root.get(xml_lang) not in (None, lang):
                root.set(xml_lang, lang)
                doc.dirty = True
            for el in doc.tree.iter("{*}docTitle") if title else []:
                text = el.find("{*}text")
                if text is not None and text.text != title:
                    text.text = title
                    doc.dirty = True


def _replace_references(book: EpubBook, old: str, new: str) -> None:
    """Point every src/href to the old image path at the new one (e.g. in the cover page)."""
    needle = posixpath.basename(old).encode()
    manifest = book.opf_doc().tree.getroot().find(f"{OPF}manifest")
    for it in manifest.findall(f"{OPF}item"):
        if it.get("media-type") not in ("application/xhtml+xml", "image/svg+xml"):
            continue
        path = _full_path(book, it.get("href", ""))
        if path not in book.data or needle not in book.data[path]:
            continue  # cheap byte check before parsing
        doc = book.get_doc(path)
        base = posixpath.dirname(path)
        for el in doc.tree.iter():
            if not isinstance(el.tag, str):
                continue
            for attr in ("src", "href", XLINK_HREF):
                value = el.get(attr)
                if value and posixpath.normpath(posixpath.join(base, unquote(value))) == old:
                    el.set(attr, posixpath.relpath(new, base))
                    doc.dirty = True


def _set_cover(book: EpubBook, data: bytes, epub3: bool) -> None:
    media_type, ext = image_type(data[:8])
    root = book.opf_doc().tree.getroot()
    md, manifest = _metadata(book), root.find(f"{OPF}manifest")
    item = cover_item(book)
    if item is not None and item.get("media-type") == media_type:
        book.set_entry(_full_path(book, item.get("href", "")), data)  # same type: swap the bytes
        return
    opf_dir = posixpath.dirname(book.opf_path)
    if item is not None:  # different type: new file name with the right extension
        old = _full_path(book, item.get("href", ""))
        stem = posixpath.splitext(old)[0]
    else:  # no cover yet: add one
        old, stem = None, posixpath.join(opf_dir, "Images", "cover")
        item = etree.SubElement(manifest, f"{OPF}item", id=_new_id(root, "cover-image"))
    new, n = stem + ext, 2
    while new in book.data:
        new, n = f"{stem}-{n}{ext}", n + 1
    book.set_entry(new, data)
    item.set("href", posixpath.relpath(new, opf_dir))
    item.set("media-type", media_type)
    if old is not None:
        book.remove_entry(old)
        _replace_references(book, old, new)
    if epub3 and "cover-image" not in (item.get("properties") or "").split():
        item.set("properties", ((item.get("properties") or "") + " cover-image").strip())
    meta = _legacy_meta(md, "cover")
    if meta is None:
        meta = etree.SubElement(md, f"{OPF}meta", name="cover")
    meta.set("content", item.get("id"))


def apply_metadata(book: EpubBook, meta: BookMeta) -> list[str]:
    """Write meta into the book. Returns a description of each change (empty = nothing changed)."""
    old = read_metadata(book)
    validate(meta, old)
    md, root = _metadata(book), book.opf_doc().tree.getroot()
    epub3 = book.epub_version.startswith("3")
    if LANG_RX.match(normalize_lang(meta.language)):
        meta.language = normalize_lang(meta.language)  # en_US -> en-US
    clean = lambda items: [x.strip() for x in items if x.strip()]  # noqa: E731
    meta.authors, meta.subjects = clean(meta.authors), clean(meta.subjects)
    changes = []

    def changed(label: str, before: object, after: object) -> bool:
        if before != after:
            changes.append(f"{label}: {before or '(empty)'} → {after or '(empty)'}")
            return True
        return False

    if changed("title", old.title, meta.title.strip()):
        _set_single(md, "title", meta.title.strip())
        _update_toc(book, title=meta.title.strip())
    if changed("authors", AUTHOR_SEP.join(old.authors), AUTHOR_SEP.join(meta.authors)):
        _set_authors(md, root, meta.authors, epub3)
    if changed("language", old.language, meta.language):
        _set_single(md, "language", meta.language)
        _update_toc(book, lang=meta.language)
    for tag in ("publisher", "date", "description"):
        if changed(tag, getattr(old, tag), getattr(meta, tag).strip()):
            _set_single(md, tag, getattr(meta, tag).strip())
    if changed("tags", ", ".join(old.subjects), ", ".join(meta.subjects)):
        for el in md.findall(f"{DC}subject"):
            md.remove(el)
        for s in meta.subjects:
            etree.SubElement(md, f"{DC}subject").text = s
    if changed(
        "series", f"{old.series} #{old.series_index}".strip(" #"), f"{meta.series} #{meta.series_index}".strip(" #")
    ):
        _set_series(md, root, meta.series.strip(), meta.series_index.strip() if meta.series.strip() else "", epub3)
    if meta.new_cover is not None:
        _set_cover(book, meta.new_cover.read_bytes(), epub3)
        changes.append(f"cover: {old.cover or '(none)'} → {meta.new_cover.name}")
    elif meta.cover_data is not None and meta.cover_data != book.data.get(old.cover):
        _set_cover(book, meta.cover_data, epub3)
        changes.append(f"cover: {old.cover or '(none)'} → the cover of the cleaned copy")
    if changes:
        if epub3:
            _touch_modified(md)
        book.opf_doc().dirty = True
    return changes


def parse_assignments(pairs: list[str]) -> dict[str, str]:
    """['title=X', 'authors=A & B'] -> {'title': 'X', ...}. Raises MetadataError on bad input."""
    known = {
        "title",
        "authors",
        "series",
        "series_index",
        "language",
        "publisher",
        "date",
        "description",
        "tags",
        "cover",
    }
    out = {}
    for pair in pairs:
        key, sep, value = pair.partition("=")
        key = key.strip().lower().replace("-", "_")
        if not sep or key not in known:
            raise MetadataError(f"Use FIELD=VALUE with FIELD one of: {', '.join(sorted(known))} (got {pair!r})")
        out[key] = value.strip()
    return out


def with_changes(meta: BookMeta, values: dict[str, str]) -> BookMeta:
    """A copy of meta with values (from parse_assignments or a form) applied."""
    new = BookMeta(**{**meta.__dict__})
    for key, value in values.items():
        value = clean_value(key, value) if key != "cover" else value
        if key == "authors":
            new.authors = [a for a in (" ".join(a.split()) for a in value.split(AUTHOR_SEP)) if a.strip(" &")]
        elif key == "tags":
            new.subjects = [" ".join(t.split()) for t in value.split(",") if t.strip()]
        elif key == "cover":
            new.new_cover = Path(value).expanduser() if value else None
        else:
            setattr(new, key, value)
    return new
