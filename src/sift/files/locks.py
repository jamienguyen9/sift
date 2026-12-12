"""Two Sift windows on one library folder: saves take turns, and each window knows about the others.
The lock and the session notes live in Sift's cache folder, never in your library."""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import socket
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import IO, Iterator, Optional

WAIT = 120.0  # seconds to wait for another window's save before giving up
STALE = 180.0  # a session note not refreshed for this long belongs to a window that is gone
HEARTBEAT = 60.0  # how often an open window refreshes its note


class FolderBusy(OSError):
    """Another Sift window kept the folder busy for too long."""


def state_dir(kind: str) -> Path:
    """~/.cache/sift/<kind> (or $XDG_CACHE_HOME/sift/<kind>)."""
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "sift" / kind


def _folder_key(folder: Path) -> str:
    try:
        folder = folder.resolve()
    except OSError:
        pass
    return hashlib.sha1(os.fsencode(str(folder))).hexdigest()[:16]


# Saving: one window at a time per folder

_guard = threading.Lock()
_held: dict[str, list] = {}  # lock file -> [thread lock, open file, depth]


@contextmanager
def folder_lock(folder: Path, wait: float = WAIT) -> Iterator[None]:
    """Hold while changing files in folder (moving to old/, renaming, swapping in a book).
    The same thread may take it again; other threads and Sift windows wait their turn."""
    path = state_dir("locks") / f"{_folder_key(folder)}.lock"
    with _guard:
        entry = _held.setdefault(str(path), [threading.RLock(), None, 0])
    if not entry[0].acquire(timeout=wait):
        raise FolderBusy("Sift is still saving in this folder; try again in a moment.")
    try:
        if entry[2] == 0:
            entry[1] = _lock_file(path, wait)
        entry[2] += 1
        try:
            yield
        finally:
            entry[2] -= 1
            if entry[2] == 0 and entry[1] is not None:
                _unlock_file(entry[1])
                entry[1] = None
    finally:
        entry[0].release()


def _lock_file(path: Path, wait: float) -> Optional[IO[bytes]]:
    """Take the OS lock on path, waiting up to `wait` seconds. None if the lock file can't be made
    (a read-only cache must not stop saving; only the cross-window guard is lost)."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fh = open(path, "a+b")
    except OSError:
        return None
    deadline = time.monotonic() + wait
    while True:
        try:
            _try_lock(fh)
            return fh
        except OSError:
            if time.monotonic() > deadline:
                fh.close()
                raise FolderBusy(
                    "Another Sift window is saving in this folder and hasn't finished; try again soon."
                ) from None
            time.sleep(0.1)


if sys.platform == "win32":  # pragma: no cover - exercised on Windows only
    import msvcrt

    def _try_lock(fh: IO[bytes]) -> None:
        fh.seek(0)
        msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)

    def _unlock_file(fh: IO[bytes]) -> None:
        try:
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
        finally:
            fh.close()

else:
    import fcntl

    def _try_lock(fh: IO[bytes]) -> None:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)

    def _unlock_file(fh: IO[bytes]) -> None:
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        finally:
            fh.close()


# Knowing about other windows


def register(folder: Path) -> Optional[Path]:
    """Note that this window has folder open. Returns the note (pass it to heartbeat/unregister)."""
    note = state_dir("sessions") / f"{os.getpid()}-{secrets.token_hex(4)}.json"
    data = {"pid": os.getpid(), "host": socket.gethostname(), "folder": _folder_key(folder)}
    try:
        note.parent.mkdir(parents=True, exist_ok=True)
        note.write_text(json.dumps(data), "utf-8")
    except OSError:
        return None
    return note


def heartbeat(note: Optional[Path]) -> None:
    """Refresh the note so other windows know this one is still open."""
    if note is not None:
        try:
            os.utime(note)
        except OSError:
            pass


def unregister(note: Optional[Path]) -> None:
    if note is not None:
        note.unlink(missing_ok=True)


def others(folder: Path, mine: Optional[Path]) -> int:
    """How many other open Sift windows have folder open (stale notes are cleared)."""
    key, host, count = _folder_key(folder), socket.gethostname(), 0
    try:
        notes = list(state_dir("sessions").glob("*.json"))
    except OSError:
        return 0
    for note in notes:
        if note == mine:
            continue
        try:
            data = json.loads(note.read_text("utf-8"))
            fresh = time.time() - note.stat().st_mtime < STALE
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        alive = fresh and (data.get("host") != host or _running(data.get("pid")))
        if not alive:
            note.unlink(missing_ok=True)
        elif data.get("folder") == key:
            count += 1
    return count


def _running(pid: object) -> bool:
    """True if a process with this id exists on this computer."""
    if not isinstance(pid, int) or pid <= 0:
        return False
    if sys.platform == "win32":  # pragma: no cover - os.kill(pid, 0) would stop the process there
        return True  # rely on the heartbeat age instead
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True
