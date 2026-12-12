"""What only a Kobo has: the `.kobo` folder that marks its drive, and the database of what you've read."""

from __future__ import annotations

import sqlite3
import unicodedata
from pathlib import Path
from typing import Optional
from urllib.parse import quote

HOME = "/mnt/onboard"  # where the Kobo sees its own drive


def is_kobo(path: Path) -> bool:
    """True if path is the root of a Kobo drive (newer Tolinos have one too)."""
    try:
        return (path / ".kobo").is_dir()
    except OSError:
        return False


def kobo_started(root: Path, path: Path) -> Optional[bool]:
    """Has the Kobo a position or notes for this file? None if its database can't say."""
    db = root / ".kobo" / "KoboReader.sqlite"
    wal = db.with_name(db.name + "-wal")
    if not db.is_file() or (wal.is_file() and wal.stat().st_size):
        return None  # missing, or changes not yet written into it
    content_id = f"file://{HOME}/" + path.relative_to(root).as_posix()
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
        return None
    return bool(notes or (row and (row[0] or row[1] or row[2])))
