"""Find a Kobo plugged in over USB, copy books to it, and eject it.
A Kobo is a USB drive with a hidden `.kobo` folder at its root (any OS)."""

from __future__ import annotations

import os
import shutil
import string
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from lxml import etree

from sift.epub.book import EpubBook
from sift.epub.kepub import make_kepub
from sift.files.library import book_stem, fmt_of, readable, scratch
from sift.files.locks import folder_lock
from sift.files.rename import safe_name

KOBO_ENV = "SIFT_KOBO"  # set to a folder to treat it as a Kobo (testing, unusual setups)
REMOVABLE_FS = {"vfat", "exfat", "msdos", "fuseblk", "fuse.exfat"}
MAX_DEPTH = 4  # how deep to look on the device for an older copy of a book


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
    stem = safe_name(readable(book_stem(src.name))) or "book"
    return stem + (".kepub.epub" if as_kepub or fmt_of(src) == "kepub" else ".epub")


def existing_copy(kobo: Kobo, name: str) -> Optional[Path]:
    """An older copy of the book already on the Kobo (same file name, any folder)."""
    target = name.casefold()
    for folder, dirs, files in os.walk(kobo.root):
        depth = len(Path(folder).relative_to(kobo.root).parts)
        dirs[:] = [d for d in dirs if not d.startswith(".") and depth < MAX_DEPTH]
        for f in files:
            if f.casefold() == target:
                return Path(folder) / f
    return None


def send(src: Path, kobo: Kobo, as_kepub: bool = True) -> tuple[Path, bool]:
    """Copy src to the Kobo (as KEPUB if asked). Returns (path on Kobo, replaced).
    An older copy is replaced in place, which keeps your reading position."""
    name = device_name(src, as_kepub)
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
            old = existing_copy(kobo, name)
            dest = old or kobo.root / name
            part = scratch(dest.parent, ".part")
            try:
                shutil.copyfile(source, part)
                os.replace(part, dest)
            finally:
                part.unlink(missing_ok=True)
    if hasattr(os, "sync"):
        os.sync()
    return dest, old is not None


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
