"""Run settings (language, spelling, grammar) and the user's ignore-word list."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Optional

if TYPE_CHECKING:
    from sift.clean.fixlist import Entry, FixList
    from sift.clean.issues import Finding
    from sift.clean.rules import Rule
    from sift.clean.spell import SpellBackend


@dataclass
class Config:
    """Settings for one run."""

    lang: str = "en-US"
    spelling: bool = True
    grammar: bool = False
    lt_remote: Optional[str] = None
    lt_public: bool = False
    lt_spelling: bool = False
    ignore: set[str] = field(default_factory=set)
    spell_freq_ignore: int = 5
    spell: Optional["SpellBackend"] = None
    warnings: list[str] = field(default_factory=list)
    rules: list["Rule"] = field(default_factory=list)  # your find-and-replace rules (rules.toml)
    fixes: Optional["FixList"] = None  # a proofreading fix list (--fixes)
    fix_matches: Optional[tuple[dict[tuple[str, int], list[tuple["Entry", "Finding"]]], list[str]]] = None  # resolved

    @property
    def base_lang(self) -> str:
        """'en-US' -> 'en'."""
        return self.lang.split("-")[0].lower()


def config_dir() -> Path:
    """Folder for saved settings: ~/.config/sift (or $XDG_CONFIG_HOME/sift)."""
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "sift"


def default_ignore_file() -> Path:
    """Where ignored words are saved (~/.config/sift/ignore.txt)."""
    return config_dir() / "ignore.txt"


def legacy_ignore_file() -> Path:
    """Ignore list from before the first rename (epub_fixer); still read so no words are lost."""
    return config_dir().parent / "epub_fixer" / "ignore.txt"


def read_words(path: Path) -> set[str]:
    """Read a word-per-line file as a lowercase set (missing or unreadable file = empty)."""
    try:
        text = path.read_text("utf-8", errors="replace")  # a Latin-1 list still mostly works
    except OSError:
        return set()
    return {w.strip().lower() for w in text.splitlines() if w.strip() and not w.startswith("#")}
