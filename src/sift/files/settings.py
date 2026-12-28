"""Saved preferences, such as the library folder, in ~/.config/sift/settings.json."""

from __future__ import annotations

import json
import secrets
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from typing import Optional

from sift.common.config import config_dir
from sift.common.filenames import side_file


def settings_file() -> Path:
    """Path of the settings file."""
    return config_dir() / "settings.json"


def _read() -> tuple[Optional[dict], str]:
    """(the saved settings, "") or (None, why the file can't be used). No file is empty settings."""
    try:
        data = json.loads(settings_file().read_text("utf-8"))
    except FileNotFoundError:
        return {}, ""
    except (OSError, ValueError) as e:
        return None, str(e)
    return (data, "") if isinstance(data, dict) else (None, "it does not hold settings")


def load_settings() -> dict:
    """All saved settings (empty if the file is missing or unreadable)."""
    return _read()[0] or {}


def settings_problem() -> str:
    """What to tell the person if settings.json can't be used ("" if it is fine)."""
    data, why = _read()
    if data is not None:
        return ""
    path = settings_file()
    return f"{path} can't be read ({why}), so it is not in use. Fix it, or the next save keeps it as {path.name}.bad."


def _set_aside_unreadable(path: Path) -> None:
    """Move a settings file that can't be used out of the way, so saving never destroys a hand edit."""
    if not path.is_file() or _read()[0] is not None:
        return
    bad, n = side_file(path, ".bad"), 2
    while bad.exists():
        bad, n = side_file(path, f".{n}.bad"), n + 1
    path.replace(bad)


def save_settings(data: dict) -> Optional[str]:
    """Write settings atomically (a crash never leaves a half-written file).
    Returns a message if they couldn't be saved; the app keeps working without saving."""
    path = settings_file()
    tmp = path.with_name(f".settings-{secrets.token_hex(4)}.tmp")  # its own: two windows may save at once
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(data, indent=2), "utf-8")
        _set_aside_unreadable(path)
        tmp.replace(path)
    except OSError as e:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        return f"Could not save settings to {path}: {e}"
    return None


def get_library() -> Optional[Path]:
    """The saved library folder, or None if unset or it no longer exists."""
    value = load_settings().get("library")
    if isinstance(value, str) and value and Path(value).is_dir():
        return Path(value)
    return None


def set_library(folder: Path) -> tuple[Path, Optional[str]]:
    """Remember folder as the library. Returns (the absolute path, a message if it couldn't be saved)."""
    folder = folder.expanduser().resolve()
    data = load_settings()
    data["library"] = str(folder)
    return folder, save_settings(data)


def forget_library() -> Optional[str]:
    """Clear the saved library folder. Returns a message if that couldn't be saved."""
    data = load_settings()
    if data.pop("library", None) is not None:
        return save_settings(data)
    return None


def get_setting(key: str, default: str = "") -> str:
    """A saved text setting (e.g. the library sort order)."""
    value = load_settings().get(key, default)
    return value if isinstance(value, str) else default


def set_setting(key: str, value: str) -> Optional[str]:
    """Save a text setting. Returns a message if it couldn't be saved."""
    data = load_settings()
    data[key] = value
    return save_settings(data)


@dataclass
class Defaults:
    """Your preferred choices: they pre-fill dialogs and drive unattended cleaning.
    Saved under "defaults" in settings.json; command-line options win."""

    format: str = "ask"  # output format: "ask", "epub" or "kepub"
    repair_markup: bool = True  # tick "repair page structure" when it is offered
    send_to_kobo: bool = True  # tick "copy to <reader>" when a reader is connected (or a send folder set)
    kobo_as_kepub: bool = True  # send plain EPUBs to a Kobo as KEPUB
    eject: bool = True  # eject the reader after sending
    kobo_folder: str = ""  # folder on the reader for new books; empty = the top of the drive
    send_folder: str = ""  # where cleaned books go when no reader is plugged in (a synced folder)
    downloads_folder: str = ""  # where i in the library looks for new downloads; empty = ~/Downloads
    rename_pattern: str = ""  # e.g. "{author} - {series} {index} - {title}"; empty = never rename
    rename_after_clean: bool = False  # rename books with the pattern after cleaning them
    cache: bool = True  # remember scans so reopening a book is instant
    spelling: bool = True  # run the spelling check
    lang: str = ""  # language to check in; empty = each book's own
    spell_freq_ignore: int = 5  # unknown words seen this often count as jargon (0 = off)
    theme: str = "galaxy"  # colour theme (built-in, Posting's, or from themes.toml)
    fonts_folder: str = ""  # where your downloaded fonts are (.ttf, .otf, .woff2, .zip)
    kobo_font_fix: bool = True  # kern table for KEPUB books and Kobo-safe names when installing fonts


FORMATS = ("ask", "epub", "kepub")


def load_defaults() -> Defaults:
    """Saved defaults; missing or invalid values fall back to the built-in ones."""
    saved = load_settings().get("defaults")
    d = Defaults()
    if not isinstance(saved, dict):
        return d
    for f in fields(Defaults):
        value = saved.get(f.name)
        if type(value) is type(getattr(d, f.name)):  # exact type: True is not accepted as a number
            setattr(d, f.name, value)
    if d.format not in FORMATS:
        d.format = "ask"
    d.spell_freq_ignore = max(d.spell_freq_ignore, 0)
    return d


def save_defaults(d: Defaults) -> Optional[str]:
    """Save the defaults (other settings are kept). Returns a message if that failed."""
    data = load_settings()
    data["defaults"] = asdict(d)
    return save_settings(data)


def update_defaults(**changes: object) -> Optional[str]:
    """Save just these defaults, keeping what was saved meanwhile (the theme, say). Returns a message
    if that failed."""
    d = load_defaults()
    for name, value in changes.items():
        setattr(d, name, value)
    return save_defaults(d)
