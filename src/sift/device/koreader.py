"""KOReader's reading progress: it keeps each book's position and notes in a '.sdr' folder.
That folder sits next to the book, under KOReader's docsettings (by path) or hashdocsettings (by content)."""

from __future__ import annotations

import hashlib
from pathlib import Path

DATA_DIRS = (".adds/koreader", "applications/koreader", "koreader")  # on a Kobo, a PocketBook, a Kindle
HOMES = ("mnt/onboard", "mnt/ext1", "mnt/us")  # how those readers see their own drive


def partial_md5(path: Path) -> str:
    """KOReader's book fingerprint: 1 KB samples at 0, 1 KB, 4 KB, 16 KB ... up to 1 GB."""
    md5 = hashlib.md5()
    with open(path, "rb") as f:
        for i in range(-1, 11):
            f.seek(0 if i < 0 else 1024 << (2 * i))  # LuaJIT shifts 1024 by -2 to 0
            sample = f.read(1024)
            if not sample:
                break
            md5.update(sample)
    return md5.hexdigest()


def koreader_started(root: Path, path: Path) -> bool:
    """True if KOReader has opened this book: it keeps a '.sdr' folder for it in any of its three places."""
    if path.with_suffix(".sdr").is_dir():  # 'Book.kepub.epub' -> 'Book.kepub.sdr', like KOReader
        return True
    rel = path.relative_to(root).with_suffix(".sdr")
    for data in (root / d for d in DATA_DIRS):
        if any((data / "docsettings" / home / rel).is_dir() for home in HOMES):
            return True
        hashed = data / "hashdocsettings"
        if hashed.is_dir():
            try:
                h = partial_md5(path)
            except OSError:
                return True  # can't tell: keep it
            if (hashed / h[:2] / f"{h}.sdr").is_dir():
                return True
    return False
