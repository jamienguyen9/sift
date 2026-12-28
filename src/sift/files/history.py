"""Change logs: which book each belongs to and what it records. The one place that answers
whether a book was cleaned, and with which log. Logs from before "version" are still read."""

from __future__ import annotations

import hashlib
import json
import re
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional

from sift.common.filenames import CHANGES_DIR, LOG_SUFFIX, OLD_DIR, book_stem, scratch, side_file
from sift.epub.metadata import BookMeta, peek_metadata
from sift.files.identity import book_key

VERSION = 1
CLEAN, METADATA = "clean", "metadata"
NUMBERED = re.compile(r"(?:\.fixed)?(?: \((\d+)\))?$")  # 'Book.fixed', 'Book (2)'


def log_path(out: Path) -> Path:
    """Where the change log of a single written book goes: changes/<name>.changes.json beside it."""
    return side_file(out.parent / CHANGES_DIR / out.name, LOG_SUFFIX)


def digest(path: Path) -> str:
    """A fingerprint of a file's bytes."""
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()[:32]


def record(kind: str, output: Path, source: Optional[BookMeta]) -> dict:
    """What ties a log to its book, whatever the files are called later: written first in every log.
    source is the book's metadata before this change."""
    data: dict = {"version": VERSION, "kind": kind, "output": output.name}
    if source is not None:
        data["source"] = {
            "title": source.title,
            "authors": list(source.authors),
            "series": source.series,
            "index": source.series_index,
        }
    try:
        data |= {"content": digest(output), "size": output.stat().st_size}
    except OSError:
        pass  # the name still ties them
    return data


@dataclass(frozen=True)
class Log:
    """What one change log says, without its list of changes."""

    path: Path
    mtime: float
    kind: str = ""  # CLEAN, METADATA or "" (unreadable or something else)
    output: str = ""  # the name of the book it wrote
    content: str = ""  # that file's digest and size
    size: int = -1
    source: Optional[tuple] = None  # book_key of the book it was made from
    restored: bool = False  # its original was put back since

    @property
    def clean(self) -> bool:
        return self.kind == CLEAN and not self.restored


def _summary(path: Path) -> dict:
    """The parts of a log worth remembering ({} if it can't be read)."""
    try:
        data = json.loads(path.read_text("utf-8"))
        kind = data.get("kind") or ("clean" if isinstance(data.get("applied"), list) else "")
        return {
            "kind": kind or (METADATA if "metadata" in data else ""),
            "output": str(data.get("output", "")),
            "content": str(data.get("content", "")),
            "size": int(data.get("size", -1)),
            "source": data.get("source"),
            "restored": bool(data.get("restored", False)),
        }
    except (OSError, ValueError, TypeError, AttributeError):
        return {}


def _source_key(source: object) -> Optional[tuple]:
    if not isinstance(source, dict):
        return None
    title, authors = source.get("title"), source.get("authors")
    series, index = source.get("series", ""), source.get("index", "")
    if not (isinstance(title, str) and isinstance(authors, list) and all(isinstance(a, str) for a in authors)):
        return None
    return book_key(BookMeta(title=title, authors=authors, series=str(series), series_index=str(index)))


def _log(path: Path, mtime: float, summary: dict) -> Log:
    values = {k: summary[k] for k in ("kind", "output", "content", "size", "restored") if k in summary}
    return Log(path, mtime, source=_source_key(summary.get("source")), **values)


def read(path: Path) -> Log:
    """One log."""
    try:
        mtime = path.stat().st_mtime
    except OSError:
        mtime = 0.0
    return _log(path, mtime, _summary(path))


def read_logs(folder: Path, saved: Optional[dict] = None, keep: Optional[dict] = None) -> list[Log]:
    """Every change log in folder. keep collects what was read, and passing that back as saved next
    time spares parsing logs that haven't changed."""
    logs = []
    try:
        paths = list(folder.glob(f"*{LOG_SUFFIX}")) if folder.is_dir() else []
    except OSError:
        return []
    for path in paths:
        try:
            st = path.stat()
        except OSError:
            continue
        key, stamp = f"{folder.name}/{path.name}", [st.st_mtime_ns, st.st_size]
        row = (saved or {}).get(key)
        known = isinstance(row, list) and len(row) == 3 and row[:2] == stamp and isinstance(row[2], dict)
        summary = row[2] if isinstance(row, list) and known else _summary(path)
        if keep is not None:
            keep[key] = [*stamp, summary]
        try:
            logs.append(_log(path, st.st_mtime, summary))
        except TypeError:  # a damaged saved row
            logs.append(read(path))
    return logs


def _is_book(folder: Path, stem: str) -> bool:
    return bool(stem) and any((folder / f"{stem}{ext}").is_file() for ext in (".epub", ".kepub.epub"))


def _claims(log: Log) -> list[tuple[str, str]]:
    """The book names a log is for: (stem, a numbered name that must not be a book of its own)."""
    if log.output:
        return [(book_stem(log.output).casefold(), "")]
    archived = book_stem(log.path.name.removesuffix(LOG_SUFFIX))  # older logs: named after the original
    m = NUMBERED.search(archived)
    base = archived[: m.start()] if m else archived
    claims = [(archived.casefold(), "")]
    if base != archived:
        claims.append((base.casefold(), archived if m and m[1] else ""))
    return claims


class Logs:
    """Some change logs, looked up by the book they belong to."""

    def __init__(self, logs: Iterable[Log]) -> None:
        self.by_name: defaultdict[str, list[tuple[Log, str]]] = defaultdict(list)
        self.by_size: defaultdict[int, list[Log]] = defaultdict(list)
        for log in logs:
            for stem, rival in _claims(log):
                self.by_name[stem].append((log, rival))
            if log.content:
                self.by_size[log.size].append(log)

    def of(self, book: Path) -> list[Log]:
        """The logs of this book: named for it or, if it was renamed outside Sift, of its exact bytes.
        Names first: hashing every book would make a big library slow to open."""
        named = self.by_name.get(book_stem(book.name).casefold(), [])
        return [log for log, rival in named if not _is_book(book.parent, rival)] or self.of_bytes(book)

    def of_bytes(self, book: Path) -> list[Log]:
        """The logs that wrote exactly these bytes."""
        try:
            same_size = self.by_size.get(book.stat().st_size, [])
            if not same_size:  # no need to read the book
                return []
            this = digest(book)
        except OSError:
            return []
        return [log for log in same_size if log.content == this]


def _newest(logs: list[Log]) -> Optional[Path]:
    # a longer name breaks a tie: 'Book (2)' was archived after 'Book'
    return max(logs, key=lambda log: (log.mtime, len(log.path.name), log.path.name)).path if logs else None


def is_clean(path: Path) -> bool:
    """A change log from a clean (a metadata edit writes one too)."""
    return read(path).clean


def find_log(book: Path) -> Optional[Path]:
    """The log of the last clean of this book: changes/ beside it (one-file mode), old/ beside it
    (library mode), or the .changes.json itself. By its exact bytes, then its name, then its story."""
    if book.name.endswith(LOG_SUFFIX):
        return book if book.is_file() else None
    paths = {side_file(book, LOG_SUFFIX), log_path(book)}
    for folder in (book.parent / CHANGES_DIR, book.parent / OLD_DIR):
        if folder.is_dir():
            paths.update(folder.glob(f"*{LOG_SUFFIX}"))
    clean = [log for log in (read(p) for p in paths if p.is_file()) if log.clean]
    logs = Logs(clean)
    if mine := logs.of_bytes(book) or logs.of(book):
        return _newest(mine)
    key = book_key(peek_metadata(book))
    return _newest([log for log in clean if key is not None and log.source == key])


def last_clean(book: Path) -> Optional[tuple[Path, Path]]:
    """(log, the file it replaced) for the last clean of a library book: what Restore undoes."""
    logs = Logs([log for log in read_logs(book.parent / OLD_DIR) if log.clean])
    log = _newest(logs.of_bytes(book) or logs.of(book))  # never by story alone: that could be another file
    return None if log is None else (log, log.with_name(log.name.removesuffix(LOG_SUFFIX)))


def files_of(book: Path) -> list[Path]:
    """The originals and change logs in old/ that belong to book, so a rename can take them along."""
    old, stem = book.parent / OLD_DIR, book_stem(book.name)
    names = re.compile(re.escape(stem) + r"( \(\d+\))?(\.kepub)?\.epub(\.changes\.json)?", re.IGNORECASE)
    found = []
    for f in sorted(old.iterdir()) if old.is_dir() else []:
        m = names.fullmatch(f.name)
        if not m or not f.is_file():
            continue
        log = f if m[3] else side_file(f, LOG_SUFFIX)
        owner = read(log).output if log.is_file() else ""
        if owner and book_stem(owner).casefold() != stem.casefold():
            continue  # another book's, whatever it is called
        if not owner and m[1] and _is_book(book.parent, stem + m[1]):
            continue
        found.append(f)
    return found


def _amend(log: Path, only_if: str = "", **changes: object) -> bool:
    """Rewrite some of a log's fields (only_if: a field it must already have). False if that failed."""
    tmp = None
    try:
        data = json.loads(log.read_text("utf-8"))
        if only_if and only_if not in data:
            return True
        data |= changes
        tmp = scratch(log.parent)
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), "utf-8")
        tmp.replace(log)
        return True
    except (OSError, ValueError, TypeError):
        return False
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


def set_output(log: Path, name: str) -> None:
    """Record that the book a log belongs to is now called name. Best effort: the file names still pair."""
    _amend(log, only_if="output", output=name)


def mark_restored(log: Path) -> bool:
    """Record that this clean was undone, so it no longer counts."""
    return _amend(log, restored=True)
