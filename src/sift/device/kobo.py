"""Find a Kobo plugged in over USB, copy books to it, and eject it.
A Kobo is a USB drive with a hidden `.kobo` folder at its root (any OS)."""

from __future__ import annotations

import os
import re
import shutil
import sqlite3
import string
import subprocess
import sys
import tempfile
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator, Optional
from urllib.parse import quote

from lxml import etree

from sift.common.filenames import book_stem, fmt_of, readable, scratch, unique_path
from sift.epub.book import EpubBook
from sift.epub.kepub import make_kepub
from sift.epub.metadata import BookMeta, clean_title, is_placeholder_author, peek_metadata
from sift.files.library import fold
from sift.files.locks import folder_lock
from sift.files.rename import RenameError, format_stem, safe_name

KOBO_ENV = "SIFT_KOBO"  # set to a folder to treat it as a Kobo (testing, unusual setups)
REMOVABLE_FS = {"vfat", "exfat", "msdos", "fuseblk", "fuse.exfat"}
MAX_DEPTH = 4  # how deep to look on the device for an older copy of a book
PLACEHOLDER_TITLES = {"", "untitled", "unknown", "no title", "book"}  # these say nothing about which book it is


@dataclass
class Kobo:
    """A connected Kobo: where it is mounted and its drive name."""

    root: Path
    name: str


def is_kobo(path: Path) -> bool:
    """True if path is the root of a Kobo drive."""
    try:
        return (path / ".kobo").is_dir()
    except OSError:
        return False


def _unescape(field: str) -> str:
    """/proc/mounts writes spaces as \\040."""
    return field.replace("\\040", " ").replace("\\011", "\t").replace("\\134", "\\")


def linux_mounts(text: Optional[str] = None) -> list[tuple[str, Path, str]]:
    """(device, mount point, filesystem) for every mount in /proc/mounts."""
    if text is None:
        try:
            text = Path("/proc/mounts").read_text()
        except OSError:
            return []
    out = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) >= 3:
            out.append((_unescape(parts[0]), Path(_unescape(parts[1])), parts[2]))
    return out


def candidates() -> list[Path]:
    """Folders where a USB drive might be mounted on this computer."""
    forced = os.environ.get(KOBO_ENV)
    if forced:
        return [Path(forced).expanduser()]
    if sys.platform == "darwin":
        return sorted(Path("/Volumes").glob("*"))
    if sys.platform == "win32":
        return [Path(f"{d}:\\") for d in string.ascii_uppercase[3:] if os.path.exists(f"{d}:\\")]
    mounts = linux_mounts()
    paths = [m for _, m, fs in mounts if fs in REMOVABLE_FS or str(m).startswith(("/media/", "/run/media/", "/mnt/"))]
    return list(dict.fromkeys(paths))


def find_kobos() -> list[Kobo]:
    """Every connected Kobo (usually zero or one)."""
    return [Kobo(p, p.name or str(p)) for p in candidates() if is_kobo(p)]


def find_kobo() -> Optional[Kobo]:
    """The first connected Kobo, or None."""
    found = find_kobos()
    return found[0] if found else None


def device_name(src: Path, as_kepub: bool) -> str:
    """File name on the Kobo: 'Book.kepub.epub' when sending as KEPUB. Kobos use FAT, which
    refuses names like 'Re:Zero.epub', so those characters are replaced."""
    stem = safe_name(re.sub(r"(?i)\.fixed$", "", readable(book_stem(src.name)))) or "book"
    return stem + (".kepub.epub" if as_kepub or fmt_of(src) == "kepub" else ".epub")


def _device_files(kobo: Kobo) -> Iterator[Path]:
    """Files on the Kobo, not in hidden folders or too deep."""
    for folder, dirs, files in os.walk(kobo.root):
        depth = len(Path(folder).relative_to(kobo.root).parts)
        dirs[:] = [d for d in dirs if not d.startswith(".") and depth < MAX_DEPTH]
        for f in files:
            yield Path(folder) / f


def existing_copy(kobo: Kobo, name: str, src: Optional[Path] = None) -> Optional[Path]:
    """An older copy of the book already on the Kobo: same file name (any folder), unless its
    metadata shows a different book than src ('Volume 1.epub' of another series)."""
    target = name.casefold()
    meta = peek_metadata(src) if src is not None else None
    return next(
        (p for p in _device_files(kobo) if p.name.casefold() == target and not different_books(meta, peek_metadata(p))),
        None,
    )


def _facts(meta: BookMeta) -> tuple[str, tuple[str, ...], str, str]:
    """(title, real authors, series, series number) to compare, '' or () where unknown."""
    title = fold(clean_title(meta.title).strip())  # 'Story | Site' and its cleaned 'Story' are one book
    authors = tuple(sorted(fold(a.strip()) for a in meta.authors if not is_placeholder_author(a)))
    series = fold(meta.series.strip())
    try:
        number = f"{float(meta.series_index):g}" if series else ""  # '1' and '1.0' are the same place
    except ValueError:
        number = meta.series_index.strip() if series else ""
    return ("" if title in PLACEHOLDER_TITLES else title), authors, series, number


def different_books(a: Optional[BookMeta], b: Optional[BookMeta]) -> bool:
    """True if two files' metadata disagree on title, authors or series place. Details missing on
    either side never count, so a same-named file without metadata is still taken as the same book."""
    if a is None or b is None:
        return False
    return any(x and y and x != y for x, y in zip(_facts(a), _facts(b)))


def _book_key(meta: Optional[BookMeta]) -> Optional[tuple]:
    """What makes two files the same book, or None if they don't say enough to tell."""
    if meta is None or fold(meta.title.strip()) in PLACEHOLDER_TITLES:
        return None
    authors = [fold(a.strip()) for a in meta.authors if not is_placeholder_author(a)]
    if not authors:
        return None
    return fold(meta.title.strip()), tuple(sorted(authors)), fold(meta.series.strip()), meta.series_index.strip()


def same_book(kobo: Kobo, src: Path) -> Optional[Path]:
    """A copy of this book under another file name: same title, authors and place in a series."""
    key = _book_key(peek_metadata(src))
    if key is None:
        return None
    books = (p for p in _device_files(kobo) if p.name.casefold().endswith(".epub") and not p.name.startswith("."))
    return next((p for p in books if _book_key(peek_metadata(p)) == key), None)


def on_device(kobo: Kobo, path: Path) -> bool:
    """True if path is stored on this Kobo."""
    return path.resolve().is_relative_to(kobo.root.resolve())


def has_copy(kobo: Kobo, src: Path) -> bool:
    """True if sending src would replace or sit beside a copy already on the Kobo."""
    if on_device(kobo, src):
        return False
    names = (device_name(src, True), device_name(src, False))
    return any(existing_copy(kobo, n, src) for n in names) or same_book(kobo, src) is not None


def reading_started(kobo: Kobo, path: Path) -> bool:
    """True if the Kobo has a position or notes for this file, or its database can't say."""
    db = kobo.root / ".kobo" / "KoboReader.sqlite"
    wal = db.with_name(db.name + "-wal")
    if not db.is_file() or (wal.is_file() and wal.stat().st_size):
        return True  # keep the file: losing a duplicate's position is worse than a duplicate
    content_id = "file:///mnt/onboard/" + path.relative_to(kobo.root).as_posix()
    ids = (unicodedata.normalize("NFC", content_id), unicodedata.normalize("NFD", content_id))
    book = "SELECT ReadStatus, ___PercentRead, DateLastRead FROM content WHERE ContentType = 6 AND ContentID IN (?, ?)"
    try:
        con = sqlite3.connect(f"file:{quote(str(db))}?immutable=1", uri=True)  # read only, leaves no journal
        try:
            row = con.execute(book, ids).fetchone()
            notes = con.execute("SELECT 1 FROM Bookmark WHERE VolumeID IN (?, ?) LIMIT 1", ids).fetchone()
        finally:
            con.close()
    except sqlite3.Error:
        return True
    return bool(notes or (row and (row[0] or row[1] or row[2])))


def clean_folder(text: str) -> str:
    """A folder for the Kobo as 'books/novels': no '..', no hidden folders, nothing FAT can't store."""
    parts = [safe_name(p) for p in text.replace("\\", "/").split("/") if p.strip(". ") and p.strip()[0] != "."]
    return "/".join(p for p in parts if p)


def _new_path(kobo: Kobo, src: Path, name: str, folder: str, pattern: str) -> Path:
    """Where a book new to the Kobo goes: folder ('' = the top), named by pattern if one is given.
    Never a file already there: that is another book (or deeper than existing_copy looks)."""
    where = kobo.root.joinpath(*filter(None, clean_folder(folder).split("/")))
    meta = peek_metadata(src)
    try:
        stem = safe_name(format_stem(pattern, meta)) if pattern and meta else ""
    except RenameError:
        stem = ""
    return unique_path(where / (stem + name[len(book_stem(name)) :]) if stem else where / name)


def send(
    src: Path, kobo: Kobo, as_kepub: bool = True, folder: str = "", pattern: str = ""
) -> tuple[Path, bool, Optional[Path]]:
    """Copy src to the Kobo (as KEPUB if asked). Returns (path on Kobo, replaced, older copy kept).
    The same file name is replaced in place (keeping your reading position) unless its metadata shows
    another book; a copy under another name goes too, unless started. New books go in folder, named by pattern."""
    name = device_name(src, as_kepub)
    kepub = name.endswith(".kepub.epub")
    stored = on_device(kobo, src)
    if stored and kepub == (fmt_of(src) == "kepub"):
        return src, False, None  # it is already there, in this format
    old: Optional[Path]
    with tempfile.TemporaryDirectory() as td:
        source = src
        if as_kepub and fmt_of(src) != "kepub":  # convert first: slow, and needs no lock
            source = Path(td) / name
            book = EpubBook(src)
            for href in book.spine:  # the built-in converter works on parsed chapters
                try:
                    book.get_doc(href)
                except etree.XMLSyntaxError:
                    pass  # a broken chapter is copied as it is
            make_kepub(book, source)
        with folder_lock(kobo.root):  # another Sift window may be copying to this Kobo too
            if stored:  # converting a book on the Kobo: its other format sits next to it
                old = src.with_name(name)
                if not old.exists() or different_books(peek_metadata(src), peek_metadata(old)):
                    old = None
            else:
                old = existing_copy(kobo, name, src)
            other = None if old or stored else same_book(kobo, src)
            if other and (fmt_of(other) == "kepub") == kepub:
                dest = other  # the same entry, whatever its case: never delete it after writing it
            elif other:
                dest = other.with_name(book_stem(other.name) + (".kepub.epub" if kepub else ".epub"))
                if _book_key(peek_metadata(dest)) != _book_key(peek_metadata(other)):
                    dest = unique_path(dest)  # 'Story.kepub.epub' can be a different book
            else:
                dest = old or (
                    unique_path(src.with_name(name)) if stored else _new_path(kobo, src, name, folder, pattern)
                )
            dest.parent.mkdir(parents=True, exist_ok=True)
            part = scratch(dest.parent, ".part")
            try:
                shutil.copyfile(source, part)
                os.replace(part, dest)
            finally:
                part.unlink(missing_ok=True)
            kept = None
            if other and other != dest:
                if reading_started(kobo, other):
                    kept = other
                else:
                    other.unlink()
    if hasattr(os, "sync"):
        os.sync()
    return dest, old is not None or (other is not None and kept is None), kept


def _run(cmd: list[str]) -> tuple[bool, str]:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, str(e)
    return r.returncode == 0, (r.stderr or r.stdout).strip()


def eject(kobo: Kobo) -> tuple[bool, str]:
    """Safely eject the Kobo. Returns (worked, message for the user)."""
    if hasattr(os, "sync"):
        os.sync()
    if sys.platform == "darwin":
        ok, err = _run(["diskutil", "eject", str(kobo.root)])
    elif sys.platform == "win32":
        drive = str(kobo.root)[:2]
        script = f'(New-Object -comObject Shell.Application).Namespace(17).ParseName("{drive}").InvokeVerb("Eject")'
        ok, err = _run(["powershell", "-NoProfile", "-Command", script])
    else:
        device = next((d for d, m, _ in linux_mounts() if m == kobo.root), None)
        if device and shutil.which("udisksctl"):
            ok, err = _run(["udisksctl", "unmount", "-b", device])
            if ok:
                _run(["udisksctl", "power-off", "-b", device])  # may need extra rights; unmount is enough
        elif shutil.which("gio"):
            ok, err = _run(["gio", "mount", "-e", str(kobo.root)])
        else:
            ok, err = _run(["umount", str(kobo.root)])
    if ok:
        return True, f"{kobo.name} ejected. You can unplug it."
    return False, f"Could not eject {kobo.name} ({err or 'unknown error'}). Eject it from your file manager."
