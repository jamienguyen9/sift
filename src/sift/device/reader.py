"""Find an e-reader plugged in over USB (or your send folder), copy books to it, and eject it.
Kobos (and newer Tolinos) have a `.kobo` folder at the drive root, PocketBooks a `system/config` folder."""

from __future__ import annotations

import os
import re
import shutil
import string
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator, Optional

from lxml import etree

from sift.common.filenames import book_stem, fmt_of, readable, scratch, unique_path
from sift.device.kobo import is_kobo, kobo_started
from sift.device.koreader import koreader_started
from sift.epub.book import EpubBook
from sift.epub.kepub import make_kepub
from sift.epub.metadata import BookMeta, clean_title, is_placeholder_author, peek_metadata
from sift.files.library import fold
from sift.files.locks import folder_lock
from sift.files.rename import RenameError, format_stem, safe_name

KOBO_ENV = "SIFT_KOBO"  # set to a folder to look for a reader only there (testing, unusual setups)
REMOVABLE_FS = {"vfat", "exfat", "msdos", "fuseblk", "fuse.exfat"}
MAX_DEPTH = 4  # how deep to look on the device for an older copy of a book
PLACEHOLDER_TITLES = {"", "untitled", "unknown", "no title", "book"}  # these say nothing about which book it is
KOBO, POCKETBOOK, FOLDER = "kobo", "pocketbook", "folder"


@dataclass
class Reader:
    """Where books are sent: a connected e-reader (kind kobo or pocketbook) or your send folder (folder)."""

    root: Path
    name: str  # the drive's name, or "the send folder"
    kind: str = KOBO

    @property
    def removable(self) -> bool:
        """A device to eject when done; your send folder is never ejected."""
        return self.kind != FOLDER


def is_pocketbook(path: Path) -> bool:
    """True if path is the root of a PocketBook drive."""
    try:
        return (path / "system" / "config").is_dir() and not is_kobo(path)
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


def find_readers() -> list[Reader]:
    """Every connected e-reader, Kobos first (usually zero or one)."""
    paths = candidates()
    kobos = [Reader(p, p.name or str(p), KOBO) for p in paths if is_kobo(p)]
    return kobos + [Reader(p, p.name or str(p), POCKETBOOK) for p in paths if is_pocketbook(p)]


def find_reader() -> Optional[Reader]:
    """The first connected e-reader, or None."""
    found = find_readers()
    return found[0] if found else None


def find_kobo() -> Optional[Reader]:
    """The first connected Kobo, or None (fonts are for Kobos only)."""
    return next((r for r in find_readers() if r.kind == KOBO), None)


def overlaps(a: Path, b: Path) -> bool:
    """True if one folder is inside the other (or they are the same)."""
    a, b = a.resolve(), b.resolve()
    return a.is_relative_to(b) or b.is_relative_to(a)


def send_folder(text: str, library: Optional[Path] = None) -> Optional[Reader]:
    """Your send folder, if it exists and stays clear of the library (or sending could replace your books)."""
    folder = Path(text.strip()).expanduser() if text.strip() else None
    if folder is None or not folder.is_absolute() or not folder.is_dir():
        return None
    if library is not None and overlaps(folder, library):
        return None
    return Reader(folder, "the send folder", FOLDER)


def find_target(folder: str = "", library: Optional[Path] = None) -> Optional[Reader]:
    """Where to send books: a connected e-reader, else your send folder, else None."""
    return find_reader() or send_folder(folder, library)


def device_name(src: Path, as_kepub: bool) -> str:
    """File name on the reader: 'Book.kepub.epub' when sending as KEPUB. Readers use FAT, which
    refuses names like 'Re:Zero.epub', so those characters are replaced."""
    stem = safe_name(re.sub(r"(?i)\.fixed$", "", readable(book_stem(src.name)))) or "book"
    return stem + (".kepub.epub" if as_kepub or fmt_of(src) == "kepub" else ".epub")


def _device_files(reader: Reader) -> Iterator[Path]:
    """Files on the reader, not in hidden folders or too deep."""
    for folder, dirs, files in os.walk(reader.root):
        depth = len(Path(folder).relative_to(reader.root).parts)
        dirs[:] = [d for d in dirs if not d.startswith(".") and depth < MAX_DEPTH]
        for f in files:
            yield Path(folder) / f


def existing_copy(reader: Reader, name: str, src: Optional[Path] = None) -> Optional[Path]:
    """An older copy of the book already on the reader: same file name (any folder), unless its
    metadata shows a different book than src ('Volume 1.epub' of another series)."""
    target = name.casefold()
    meta = peek_metadata(src) if src is not None else None
    return next(
        (
            p
            for p in _device_files(reader)
            if p.name.casefold() == target and not different_books(meta, peek_metadata(p))
        ),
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


def same_book(reader: Reader, src: Path) -> Optional[Path]:
    """A copy of this book under another file name: same title, authors and place in a series."""
    key = _book_key(peek_metadata(src))
    if key is None:
        return None
    books = (p for p in _device_files(reader) if p.name.casefold().endswith(".epub") and not p.name.startswith("."))
    return next((p for p in books if _book_key(peek_metadata(p)) == key), None)


def on_device(reader: Reader, path: Path) -> bool:
    """True if path is stored on this reader (or in the send folder)."""
    return path.resolve().is_relative_to(reader.root.resolve())


def has_copy(reader: Reader, src: Path) -> bool:
    """True if sending src would replace or sit beside a copy already on the reader."""
    if on_device(reader, src):
        return False
    names = (device_name(src, True), device_name(src, False))
    return any(existing_copy(reader, n, src) for n in names) or same_book(reader, src) is not None


def reading_started(reader: Reader, path: Path) -> Optional[bool]:
    """Have you started this file, in KOReader or the reader's own app? None if that can't be told
    (a PocketBook's or your send folder's own records aren't read): such a file is kept."""
    if koreader_started(reader.root, path):
        return True
    return kobo_started(reader.root, path) if reader.kind == KOBO else None


def kept_reason(reader: Reader, path: Path) -> str:
    """Why an older copy stayed, for the message after sending."""
    if reading_started(reader, path):
        return "you have started reading that copy"
    return f"Sift can't tell whether you have started reading it on {reader.name}"


def clean_folder(text: str) -> str:
    """A folder on the reader as 'books/novels': no '..', no hidden folders, nothing FAT can't store."""
    parts = [safe_name(p) for p in text.replace("\\", "/").split("/") if p.strip(". ") and p.strip()[0] != "."]
    return "/".join(p for p in parts if p)


def _new_path(reader: Reader, src: Path, name: str, folder: str, pattern: str) -> Path:
    """Where a book new to the reader goes: folder ('' = the top), named by pattern if one is given.
    Never a file already there: that is another book (or deeper than existing_copy looks)."""
    where = reader.root.joinpath(*filter(None, clean_folder(folder).split("/")))
    meta = peek_metadata(src)
    try:
        stem = safe_name(format_stem(pattern, meta)) if pattern and meta else ""
    except RenameError:
        stem = ""
    return unique_path(where / (stem + name[len(book_stem(name)) :]) if stem else where / name)


def send(
    src: Path, reader: Reader, as_kepub: bool = True, folder: str = "", pattern: str = ""
) -> tuple[Path, bool, Optional[Path]]:
    """Copy src to the reader (as KEPUB if asked). Returns (path there, replaced, older copy kept).
    The same file name is replaced in place (keeping your reading position) unless its metadata shows
    another book; a copy under another name goes too, unless started. New books go in folder, named by pattern."""
    name = device_name(src, as_kepub)
    kepub = name.endswith(".kepub.epub")
    stored = on_device(reader, src)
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
        with folder_lock(reader.root):  # another Sift window may be copying to this reader too
            if stored:  # converting a book on the reader: its other format sits next to it
                old = src.with_name(name)
                if not old.exists() or different_books(peek_metadata(src), peek_metadata(old)):
                    old = None
            else:
                old = existing_copy(reader, name, src)
            other = None if old or stored else same_book(reader, src)
            if other and (fmt_of(other) == "kepub") == kepub:
                dest = other  # the same entry, whatever its case: never delete it after writing it
            elif other:
                dest = other.with_name(book_stem(other.name) + (".kepub.epub" if kepub else ".epub"))
                if _book_key(peek_metadata(dest)) != _book_key(peek_metadata(other)):
                    dest = unique_path(dest)  # 'Story.kepub.epub' can be a different book
            else:
                dest = old or (
                    unique_path(src.with_name(name)) if stored else _new_path(reader, src, name, folder, pattern)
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
                if reading_started(reader, other) is not False:  # started, or can't tell: keep it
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


def eject(reader: Reader) -> tuple[bool, str]:
    """Safely eject the reader. Returns (worked, message for the user)."""
    if hasattr(os, "sync"):
        os.sync()
    if sys.platform == "darwin":
        ok, err = _run(["diskutil", "eject", str(reader.root)])
    elif sys.platform == "win32":
        drive = str(reader.root)[:2]
        script = f'(New-Object -comObject Shell.Application).Namespace(17).ParseName("{drive}").InvokeVerb("Eject")'
        ok, err = _run(["powershell", "-NoProfile", "-Command", script])
    else:
        device = next((d for d, m, _ in linux_mounts() if m == reader.root), None)
        if device and shutil.which("udisksctl"):
            ok, err = _run(["udisksctl", "unmount", "-b", device])
            if ok:
                _run(["udisksctl", "power-off", "-b", device])  # may need extra rights; unmount is enough
        elif shutil.which("gio"):
            ok, err = _run(["gio", "mount", "-e", str(reader.root)])
        else:
            ok, err = _run(["umount", str(reader.root)])
    if ok:
        return True, f"{reader.name} ejected. You can unplug it."
    return False, f"Could not eject {reader.name} ({err or 'unknown error'}). Eject it from your file manager."
