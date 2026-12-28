"""Split a long book into volumes by chapter ranges, e.g. "1-500, 501-1000, 1001-".
Each chapter file goes whole into one volume; front matter goes into every volume."""

from __future__ import annotations

import posixpath
import re
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from lxml import etree

from sift.common.constants import CONTENT_TYPES
from sift.common.filenames import book_stem, fit
from sift.common.textutil import DASHES, squash
from sift.epub.book import EpubBook, parse_xml
from sift.epub.metadata import DC, OPF, apply_metadata, read_metadata, with_changes
from sift.epub.obfuscation import font_keys, rekey_fonts
from sift.epub.prune import EPUB_TYPE, remove_documents, resolve, set_ncx_uid
from sift.epub.writer import write_epub
from sift.epub.xmlutil import local

# "Chapter 12", "Ch. 12", "Episode 12", or a leading number: "12: Title", "12"
CHAPTER_RX = re.compile(r"(?i)\b(?:chapter|chap|ch|episode|ep)\.?\s*(\d+)")
LEADING_RX = re.compile(r"^\s*(\d+)\s*(?=$|[" + DASHES + r":.)\]])")  # dashes first: "-" must not make a range
EVERY_RX = re.compile(r"(?i)^\s*(?:every|each)\s+(\d+)\s*$")
RANGE_RX = re.compile(r"(?i)^\s*(\d+)\s*(?:([" + DASHES + r"]|to\b)\s*(\d+)?)?\s*[:=]?\s*(.*?)\s*$")
DEFAULT_PATTERN = "{title} Vol. {n}"


class SplitError(ValueError):
    """Bad volume ranges or title pattern, with a message for the user."""


@dataclass
class Chapter:
    """One chapter: its number (used in ranges), title and files."""

    number: int
    label: str
    hrefs: list[str] = field(default_factory=list)


@dataclass
class Contents:
    """The book cut into front matter and chapters."""

    front: list[str]  # files that go into every volume (cover, info page...)
    chapters: list[Chapter]
    numbered: bool  # True: numbers come from chapter titles; False: positions 1, 2, 3...


@dataclass
class Volume:
    """One planned volume."""

    n: int
    chapters: list[Chapter]
    name: str = ""

    @property
    def first(self) -> int:
        return self.chapters[0].number

    @property
    def last(self) -> int:
        return self.chapters[-1].number


# Reading the chapter list


def _parse(book: EpubBook, href: str) -> Optional[etree._Element]:
    try:
        if book.media_types.get(href) in CONTENT_TYPES:
            return book.parse_content(href)[0].getroot()
        return parse_xml(book.data[href])
    except (KeyError, etree.XMLSyntaxError):
        return None


def toc_labels(book: EpubBook) -> dict[str, str]:
    """File -> its title in the table of contents (toc.ncx or the EPUB 3 nav page)."""
    labels: dict[str, str] = {}
    for href in book.toc_docs:
        root = _parse(book, href)
        if root is None:
            continue
        base = posixpath.dirname(href)
        if local(root.tag) == "ncx":
            for nav in root.iter("{*}navPoint"):
                text, content = nav.find("{*}navLabel/{*}text"), nav.find("{*}content")
                target = resolve(base, content.get("src", "")) if content is not None else None
                if target and text is not None:
                    labels.setdefault(target, squash("".join(text.itertext())))
        else:
            for nav in root.iter("{*}nav"):
                if "toc" not in (nav.get(EPUB_TYPE) or "").split():
                    continue
                for a in nav.iter("{*}a"):
                    target = resolve(base, a.get("href", ""))
                    if target:
                        labels.setdefault(target, squash("".join(a.itertext())))
    return labels


def _heading(book: EpubBook, href: str) -> str:
    """First heading (or the page title) of a file, for books without a table of contents."""
    root = _parse(book, href)
    if root is None:
        return ""
    for tag in ("h1", "h2", "h3", "title"):
        for el in root.iter(f"{{*}}{tag}"):
            text = squash("".join(el.itertext()))
            if text:
                return text
    return ""


def chapter_number(label: str) -> Optional[int]:
    """'Chapter 12: Dawn' -> 12, '12: Dawn' -> 12, 'Prologue' -> None."""
    label = squash(label)  # 'Chapter\u200c \u200c2277' is chapter 2277
    m = CHAPTER_RX.search(label) or LEADING_RX.match(label)
    return int(m.group(1)) if m else None


def read_contents(book: EpubBook) -> Contents:
    """Work out the chapters and their numbers: from their titles when most have one and they
    never go down, else by position. Unnumbered files after chapter 1 (side stories) join
    the chapter before them. The nav page goes in every volume, wherever the spine has it."""
    nav = [h for h in book.spine if h == book.nav_href]  # last in some books: not the last chapter's
    spine = [h for h in book.spine if h != book.nav_href]
    toc = toc_labels(book)
    labels = [toc.get(h) or _heading(book, h) or posixpath.splitext(posixpath.basename(h))[0] for h in spine]
    nums = [chapter_number(x) for x in labels]
    found = [n for n in nums if n is not None]
    if len(found) >= max(2, 0.6 * len(spine)) and all(a <= b for a, b in zip(found, found[1:])):
        first = next(i for i, n in enumerate(nums) if n is not None)
        chapters: list[Chapter] = []
        for href, label, n in zip(spine[first:], labels[first:], nums[first:]):
            if n is not None and (not chapters or n != chapters[-1].number):
                chapters.append(Chapter(n, label, [href]))
            else:  # unnumbered page or second part of the same chapter
                chapters[-1].hrefs.append(href)
        return Contents(spine[:first] + nav, chapters, True)
    front = []
    if spine and ("cover" in spine[0].lower() or labels[0].lower() == "cover"):
        front = spine[:1]
    rest = [(h, x) for h, x in zip(spine, labels) if h not in front]
    return Contents(front + nav, [Chapter(k, x, [h]) for k, (h, x) in enumerate(rest, 1)], False)


# Planning volumes


def _items(spec: str) -> list[str]:
    """One volume per line; on a single line, commas or semicolons also separate volumes."""
    lines = [x for x in spec.splitlines() if x.strip()]
    if len(lines) == 1:
        lines = [x for x in re.split(r"[,;]", lines[0]) if x.strip()]
    return lines


def _gaps(chapters: list[Chapter], used: set[int]) -> list[str]:
    """'Chapters 501-600 (100) are not in any volume.' for every run of unused chapters."""
    out, run = [], []
    for k, c in enumerate(chapters + [None]):
        if c is not None and k not in used:
            run.append(c)
            continue
        if run:
            what = f"Chapter {run[0].number}" if len(run) == 1 else f"Chapters {run[0].number}-{run[-1].number}"
            out.append(f"{what} ({len(run)}) {'is' if len(run) == 1 else 'are'} not in any volume.")
            run = []
    return out


def plan_volumes(spec: str, contents: Contents) -> tuple[list[Volume], list[str]]:
    """Turn "1-500, 501-1000: Name, 1001-" or "every 500" into (volumes, warnings).
    Raises SplitError for ranges that can't work (overlapping, out of order, empty)."""
    chapters = contents.chapters
    if not chapters:
        raise SplitError("No chapters found in this book.")
    if not spec.strip():
        raise SplitError("Enter chapter ranges, e.g. 1-500, 501-1000, 1001-  (or: every 500).")
    every = EVERY_RX.match(spec)
    if every:
        size = int(every.group(1))
        if size < 1:
            raise SplitError("Use a volume size of at least 1 chapter.")
        even = [Volume(k + 1, chapters[i : i + size]) for k, i in enumerate(range(0, len(chapters), size))]
        return even, ([] if len(even) > 1 else ["This makes a single volume with every chapter."])
    vols: list[Volume] = []
    used: set[int] = set()
    last_num = chapters[-1].number
    for item in _items(spec):
        m = RANGE_RX.match(item)
        if not m:
            raise SplitError(f'Can\'t read "{item.strip()}". Use ranges like 1-500 or 501- (to the end).')
        start = int(m.group(1))
        end = start if not m.group(2) else int(m.group(3)) if m.group(3) else last_num
        where = f'"{item.strip()}"'
        if start > last_num:
            raise SplitError(f"{where}: the last chapter is {last_num}.")
        if end < start:
            raise SplitError(f"{where}: the range goes backwards.")
        if m.group(3) and end > last_num:
            raise SplitError(f"{where}: the last chapter is {last_num}.")
        picked = [k for k, c in enumerate(chapters) if start <= c.number <= end]
        if not picked:
            raise SplitError(f"{where}: no chapters in that range.")
        if vols and picked[0] <= max(used):
            raise SplitError(f"{where} overlaps or comes before the volume above it. List volumes in order.")
        used.update(picked)
        vols.append(Volume(len(vols) + 1, [chapters[k] for k in picked], m.group(4).strip()))
    warnings = _gaps(chapters, used)
    if len(vols) == 1 and not warnings:
        warnings.append("This makes a single volume with every chapter.")
    return vols, warnings


def volume_title(pattern: str, title: str, vol: Volume) -> str:
    """Fill in the title pattern. A volume name, if given, is added as ': Name' unless {name} is used."""
    try:
        text = pattern.format(title=title, n=vol.n, first=vol.first, last=vol.last, name=vol.name)
    except (KeyError, IndexError, ValueError) as e:
        raise SplitError(f"Title pattern: use {{title}}, {{n}}, {{first}}, {{last}} or {{name}} ({e}).") from None
    if vol.name and "{name}" not in pattern:
        text += f": {vol.name}"
    text = " ".join(text.split())
    if not text:
        raise SplitError("The title pattern gives an empty title.")
    return text


def volume_names(src: Path, count: int) -> list[str]:
    """File names: 'Book Vol. 1.epub' ... ('Vol. 01' when there are 10 or more)."""
    stem = book_stem(src.name)
    ext = src.name[len(stem) :] or ".epub"
    width = len(str(count))
    return [fit(stem, f" Vol. {n:0{width}d}{ext}") for n in range(1, count + 1)]


# Building a volume


def new_identifier(book: EpubBook, seed_suffix: str) -> str:
    """Give the book its own id, made from its old one and seed_suffix (readers treat one id as one book)."""
    root = book.opf_doc().tree.getroot()
    md = root.find(f"{OPF}metadata")
    ids = md.findall(f"{DC}identifier")
    main = next((i for i in ids if i.get("id") == root.get("unique-identifier")), ids[0] if ids else None)
    if main is None:
        main = etree.SubElement(md, f"{DC}identifier", id="volume-id")
        root.set("unique-identifier", "volume-id")
    seed = (main.text or "").strip() + seed_suffix
    uid = f"urn:uuid:{uuid.uuid5(uuid.NAMESPACE_URL, seed)}"
    main.text = uid
    for i in ids:  # an ISBN belongs to the book it came with
        scheme = " ".join(v for k, v in i.attrib.items() if k.endswith("scheme")).lower()
        if i is not main and ("isbn" in scheme or "isbn" in (i.text or "").lower()):
            md.remove(i)
    return uid


def build_volume(book: EpubBook, contents: Contents, vol: Volume, title: str) -> EpubBook:
    """A copy of book holding only the front matter and vol's chapters, with new title and id."""
    v = book.clone()
    keep = set(contents.front) | {h for c in vol.chapters for h in c.hrefs}
    remove_documents(v, {h for h in book.spine if h not in keep})
    keys = font_keys(v)
    set_ncx_uid(v, new_identifier(v, f"#volume-{vol.n}"))
    rekey_fonts(v, keys, font_keys(v))  # obfuscated fonts are keyed to the id

    meta = read_metadata(v)
    series = meta.series or meta.title or title
    apply_metadata(v, with_changes(meta, {"title": title, "series": series, "series_index": str(vol.n)}))
    return v


def write_volumes(
    book: EpubBook,
    contents: Contents,
    vols: list[Volume],
    pattern: str,
    outs: list[Path],
    progress: Optional[Callable[[str, int, int], None]] = None,
) -> list[str]:
    """Build and write each volume to the matching path in outs. Returns the volume titles."""
    title = read_metadata(book).title or book_stem(book.path.name)
    titles = []
    for k, (vol, out) in enumerate(zip(vols, outs)):
        if progress is not None:
            progress(f"Writing volume {k + 1} of {len(vols)}", k, len(vols))
        name = volume_title(pattern, title, vol)
        write_epub(build_volume(book, contents, vol, name), out)
        titles.append(name)
    return titles
