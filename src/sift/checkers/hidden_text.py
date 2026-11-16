"""Hidden or disguised characters: zero-width spam and lookalike letters."""

from __future__ import annotations

import itertools
import unicodedata
from typing import Optional

from sift.checkers.base import INJECT, Checker, register
from sift.clean.issues import Finding, Op
from sift.common.textutil import CONFUSABLES, INVISIBLE_RX, SUSPICIOUS_RX, WORD_RX, script_of, stray_zero_width
from sift.epub.book import Paragraph

NON_LATIN_LANGS = {"ru", "uk", "bg", "sr", "mk", "be", "kk", "ky", "mn", "tg", "el"}


def zero_width_spam(para: "Paragraph") -> int:
    """How many zero-width characters to strip here (0 = leave it alone). Stripped when the
    chapter is full of them, a Latin paragraph has 3+, or there are no letters. Non-Latin
    text is skipped: Persian and Indic scripts need these characters."""
    text = para.text
    n = len(stray_zero_width(text))
    if not n:
        return 0
    letters = [c for c in text if c.isalpha()]
    latin = not letters or sum(c.isascii() for c in letters) / len(letters) >= 0.9
    if not latin:
        return 0
    return n if para.doc.zw_heavy or not letters or n >= 3 else 0


@register
class ZeroWidthSpam(Checker):
    """Strip zero-width characters from fingerprinted paragraphs."""

    id, section, title, priority = "zero_width", INJECT, "Zero-width characters scattered through text", 35
    meta_ok = True

    def prepare(self, book, cfg):
        for d in book.docs:
            d.zw_heavy = sum(len(stray_zero_width(p.text)) for p in d.paragraphs) >= 20

    def check(self, para):
        n = zero_width_spam(para)
        if n:
            yield Finding(
                0,
                len(para.text),
                None,
                "hidden zero-width characters (anti-copy fingerprint)",
                f"{n} invisible characters in this paragraph; removing them changes nothing visible",
                op=Op.STRIP_INVISIBLE,
                default=True,
            )


@register
class Homoglyphs(Checker):
    """Words containing Cyrillic/Greek/math letters that look Latin ('ѕhоuld', 'сhoked')."""

    id, section, title, priority = "homoglyph", INJECT, "Lookalike letters from another alphabet", 20
    meta_ok = True

    def prepare(self, book, cfg):
        self.enabled = cfg.base_lang not in NON_LATIN_LANGS
        self.spell = cfg.spell

    def _guess(self, mapped: str) -> Optional[str]:
        """'stroтger': try each Latin letter for the 1-2 unmappable characters, keep a real word."""
        odd = [k for k, c in enumerate(mapped) if c.isalpha() and not c.isascii()]
        if not self.spell or not 1 <= len(odd) <= 2:
            return None
        hits = set()
        for combo in itertools.product("abcdefghijklmnopqrstuvwxyz", repeat=len(odd)):
            chars = list(mapped)
            for k, c in zip(odd, combo):
                chars[k] = c.upper() if mapped[k].isupper() else c
            w = "".join(chars)
            if self.spell.known(w.lower()):
                hits.add(w)
        return hits.pop() if len(hits) == 1 else None

    def check(self, para):
        t = para.text
        if t.isascii() or not SUSPICIOUS_RX.search(t):
            return
        letters = [c for c in t if c.isalpha()]
        latin_majority = bool(letters) and sum(c.isascii() for c in letters) / len(letters) >= 0.9
        for m in WORD_RX.finditer(t):
            core = INVISIBLE_RX.sub("", m.group())
            if core.isascii():
                continue  # soft hyphens / zero-width chars: other checks
            letters = [c for c in core if c.isalpha()]  # ’ in "Yuan’s" is punctuation, not a script
            scripts = {script_of(c) for c in letters}
            if scripts <= {"LATIN"}:
                continue
            mixed = "LATIN" in scripts
            if not (mixed or latin_majority):
                continue  # a genuine foreign-language word
            mapped = unicodedata.normalize("NFKC", core).translate(CONFUSABLES)
            if not all(c.isascii() for c in mapped if c.isalpha()):
                if mixed:
                    guess = self._guess(mapped)
                    yield Finding(
                        m.start(),
                        m.end(),
                        guess,
                        "mixed-alphabet word (no clean Latin equivalent)",
                        f"“{core}” mixes alphabets" + (f"; best guess “{guess}”" if guess else "; edit it by hand (e)"),
                        default=False,
                    )
                continue
            key = "lookalike letters inside a Latin word" if mixed else "whole word in lookalike letters"
            yield Finding(m.start(), m.end(), mapped, key, f"“{core}” → “{mapped}” (looks identical, isn't)")
