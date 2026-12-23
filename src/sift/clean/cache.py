"""Saved scans: reopening a book skips the slow checks and keeps your picks.
The key hashes the book, the scan settings and Sift's source, so any change means a fresh
scan. The book is still loaded each time (fixes need the parsed pages)."""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import secrets
import zlib
from pathlib import Path
from typing import Optional

from sift.checkers import all_checkers
from sift.checkers.spelling import ignore_form
from sift.clean.issues import Finding, Issue
from sift.common.config import Config
from sift.epub.book import EpubBook

VERSION = 1
MAX_ENTRIES = 30  # older saved scans are deleted
_CODE: Optional[str] = None


def cache_dir() -> Path:
    """~/.cache/sift/scans (or $XDG_CACHE_HOME/sift/scans)."""
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "sift" / "scans"


def _code_fingerprint() -> str:
    """Hash of Sift's source: changed code never reuses old scans."""
    global _CODE
    if _CODE is None:
        h = hashlib.sha256()
        for f in sorted(Path(__file__).parents[1].rglob("*.py")):  # the whole sift package
            h.update(f.read_bytes())
        _CODE = h.hexdigest()
    return _CODE


def scan_key(path: Path, cfg: Config) -> str:
    """Key for this book with these settings. The ignore list is left out (see load_scan)."""
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    spell = getattr(cfg.spell, "name", "") if cfg.spell else ""
    opts = [VERSION, cfg.lang, cfg.spelling, cfg.grammar, cfg.lt_remote, cfg.lt_public, cfg.lt_spelling]
    rules = [r.fingerprint() for r in cfg.rules]  # changing a rule means a fresh scan
    h.update(json.dumps(opts + [cfg.spell_freq_ignore, spell, rules]).encode())
    h.update(_code_fingerprint().encode())
    return h.hexdigest()


def _file(key: str) -> Path:
    return cache_dir() / f"{key}.json.gz"


def _read(key: str) -> Optional[dict]:
    try:
        with gzip.open(_file(key), "rt", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) and data.get("version") == VERSION else None
    except (OSError, ValueError, EOFError, zlib.error):  # missing, damaged or from an old version
        return None


def _mtime(p: Path) -> float:
    try:
        return p.stat().st_mtime
    except OSError:
        return 0.0  # deleted meanwhile (another Sift running)


def _write(key: str, data: dict) -> None:
    """Write atomically, then delete the oldest saved scans beyond MAX_ENTRIES.
    Best effort: a full disk or unwritable cache folder never stops a scan."""
    folder = cache_dir()
    tmp = folder / f".{key}-{secrets.token_hex(4)}.tmp"  # its own: two windows may save one book
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with gzip.open(tmp, "wt", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False)
        tmp.replace(_file(key))
        for p in sorted(folder.glob("*.json.gz"), key=_mtime, reverse=True)[MAX_ENTRIES:]:
            p.unlink(missing_ok=True)
    except OSError:
        pass
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass


def save_scan(key: str, issues: list[Issue], warnings: list[str]) -> None:
    """Save a finished scan."""
    rows = [
        [i.para.doc.href, i.para.index, i.checker.id, list(i.f), i.original, i.default, [c.id for c in i.covers]]
        for i in issues
    ]
    _write(key, {"version": VERSION, "issues": rows, "warnings": warnings})


def load_scan(key: str, book: EpubBook, cfg: Config) -> Optional[list[Issue]]:
    """The saved scan for a loaded book, or None (none saved, or it doesn't fit the book).
    Restores your picks and typed fixes; drops spelling issues for words now ignored."""
    data = _read(key)
    if data is None:
        return None
    docs = {d.href: d for d in book.docs}
    checkers = {c.id: c() for c in all_checkers()}
    selected = set(data.get("selected", []))
    custom = data.get("custom", {})
    issues: list[Issue] = []
    at: dict[int, Issue] = {}
    covers: list[tuple[Issue, list[int]]] = []
    try:
        for pos, (href, index, checker_id, f, original, default, covered) in enumerate(data["issues"]):
            para = docs[href].paragraphs[index]
            finding = Finding(*f)
            if para.text[finding.start : finding.end] != original:
                return None  # the book does not match what was saved
            word = checkers[checker_id].ignore_word(para, finding)
            if word is not None and ignore_form(word) in cfg.ignore:
                continue
            if "selected" in data:
                default = pos in selected
            at[pos] = Issue(pos, checkers[checker_id], para, finding, original, default, custom.get(str(pos)))
            issues.append(at[pos])
            if covered:
                covers.append((at[pos], covered))
        for issue, covered in covers:
            issue.covers = tuple(at[k] for k in covered if k in at)
    except (KeyError, IndexError, TypeError, ValueError):
        return None
    cfg.warnings.extend(w for w in data.get("warnings", []) if w not in cfg.warnings)  # no repeats
    return issues


def save_choices(key: str, issues: list[Issue], selected: set[int]) -> None:
    """Remember what you selected and typed in the review, for next time."""
    data = _read(key)
    if data is None:
        return
    data["selected"] = sorted(selected)
    data["custom"] = {str(i.id): i.custom for i in issues if i.custom is not None}
    _write(key, data)


def clear_cache() -> int:
    """Delete every saved scan. Returns how many were deleted."""
    try:
        files = list(cache_dir().glob("*.json.gz")) if cache_dir().is_dir() else []
    except OSError:
        return 0
    for p in files:
        try:
            p.unlink(missing_ok=True)
        except OSError:
            pass
    return len(files)
