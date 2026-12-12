"""Spelling dictionaries: pyspellchecker and/or Hunspell (spylls), both optional."""

from __future__ import annotations

from typing import Callable, Optional

from sift.common.config import Config
from sift.common.textutil import doublings, edits1

# Common words both dictionaries miss. Book-specific words go in the ignore list.
EXTRA_WORDS = {
    "dreamt",
    "comms",
    "comm",
    "medkit",
    "medkits",
    "themself",
    "hoody",
    "draught",
    "offputting",
    "minimalistic",
    "animalistic",
    "webtoon",
    "yay",
    "whoah",
    "agh",
    "snarky",
    "snarkiness",
    "smartwatch",
    "livestream",
    "selfie",
    "emoji",
    "wifi",
    "gameplay",
    "playthrough",
    "spawn",
    "respawn",
    "noob",
    "okay",
    "mic",
    "teleported",
    "teleporting",
    "doppelganger",
    "ninja",
    "strategize",
    "strategized",
    "strategizing",
    "strategise",
    "strategised",
    "fanfic",
    "fanfics",
    "katana",
    "samurai",
    "dojo",
    "sensei",
    "kimono",
    "ramen",
    "sushi",
    "tofu",
    "kimchi",
    "manga",
    "anime",
    "otaku",
    "wyvern",
    "wyverns",
    "ziggurat",
    "ziggurats",
    "glaive",
    "glaives",
    "halberd",
    "halberds",
    "pauldron",
    "pauldrons",
    "greatsword",
    "greatswords",
    "longsword",
    "longswords",
    "shuriken",
    "shurikens",
    "kunai",
    "naginata",
    "naginatas",
    "kata",
    "katas",
    "melee",
    "elven",
    "tsked",
    "tsking",
    "tsks",
    "scrying",
    "philtrum",
    "nasolabial",
    "netizen",
    "netizens",
    "cyber",
    "entendre",
    "posteriori",
    "porcini",
    "germaphobe",
    "undefeatable",
}


_BACKENDS: dict[str, tuple[Optional["SpellBackend"], list[str]]] = {}  # language -> backend, warnings


class SpellBackend:
    """pyspellchecker (fast suggestions) plus optional Hunspell (more words).
    A word is 'known' if either dictionary has it."""

    def __init__(
        self,
        known: Callable[[str], bool],
        suggest: Callable[[str], Optional[str]],
        freq: Callable[[str], int],
        name: str,
    ):
        self._known, self._suggest, self.freq, self.name = known, suggest, freq, name
        self._kc: dict[str, bool] = {}
        self._sc: dict[str, Optional[str]] = {}

    def known(self, w: str) -> bool:
        """True if any dictionary knows the word (cached)."""
        if w not in self._kc:
            self._kc[w] = w in EXTRA_WORDS or bool(self._known(w))
        return self._kc[w]

    def suggest(self, w: str) -> Optional[str]:
        """Best correction for the word, or None (cached)."""
        if w not in self._sc:
            s = self._suggest(w)
            self._sc[w] = s if s and s != w else None
        return self._sc[w]

    @classmethod
    def create(cls, cfg: Config) -> Optional["SpellBackend"]:
        """A backend for cfg.lang from what is installed, or None. Reused across books in one run."""
        if cfg.lang not in _BACKENDS:
            warnings: list[str] = []
            _BACKENDS[cfg.lang] = (cls._build(cfg.lang, warnings), warnings)
        backend, warnings = _BACKENDS[cfg.lang]
        cfg.warnings.extend(warnings)
        return backend

    @classmethod
    def _build(cls, lang: str, warnings: list[str]) -> Optional["SpellBackend"]:
        base_lang = lang.split("-")[0].lower()
        freq: dict[str, int] = {}
        try:
            from spellchecker import SpellChecker

            freq = SpellChecker(language=base_lang).word_frequency.dictionary
        except ImportError:
            pass
        except Exception as e:  # language not bundled, etc.
            warnings.append(f"pyspellchecker unavailable: {e}")
        hun = None
        try:
            from spylls.hunspell import Dictionary

            region = lang.replace("-", "_")
            for name in dict.fromkeys([region, "en_US" if base_lang == "en" else region]):
                try:
                    hun = Dictionary.from_files(name)
                    break
                except Exception:
                    continue
        except ImportError:
            pass
        if not freq and hun is None:
            warnings.append("No spelling backend (pip install pyspellchecker spylls); spelling limited.")
            return None

        def known(w: str) -> bool:
            if w in freq:
                return True
            try:
                return bool(hun is not None and hun.lookup(w))
            except Exception:
                return False

        def suggest(w: str) -> Optional[str]:
            if freq:
                # Our own edit search: pyspellchecker's correction() is ~100x slower.
                cands = [c for c in edits1(w) if c in freq]
                if not cands and len(w) <= 8:  # docs: distance 1 for long words
                    cands = [c for e in edits1(w) for c in edits1(e) if c in freq]
                if not cands:  # 'dessicated': two doubling slips, cheap to try on long words
                    cands = [c for c in doublings(w) if c in freq]
                return max(cands, key=lambda c: (freq[c], c)) if cands else None
            return next(iter(hun.suggest(w)), None) if hun is not None else None

        name = " + ".join(n for n, ok in (("pyspellchecker", freq), ("hunspell", hun is not None)) if ok)
        return cls(known, suggest, lambda w: freq.get(w, 0), name)
