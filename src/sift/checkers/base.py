"""The Checker base classes, the checker registry and the report section names."""

from __future__ import annotations

import re
from typing import Iterator, Optional

from sift.clean.issues import Finding
from sift.common.config import Config
from sift.common.textutil import span_back
from sift.epub.book import EpubBook, Paragraph


class Checker:
    """Base class. Subclass, decorate with @register, implement check()."""

    id = "base"
    section = "Misc"
    title = "Issue"
    default_selected = True
    languages: Optional[set[str]] = None  # None = any language
    enabled = True
    priority = 0  # on overlap, findings from a higher-priority checker win
    meta_ok = False  # also run on page titles and table-of-contents labels

    def prepare(self, book: EpubBook, cfg: Config) -> None:
        """Optional whole-book pass (statistics, external tools)."""

    def restore(self, book: EpubBook, cfg: Config) -> None:
        """Instead of prepare() when findings come from a saved scan: set up what applying them needs."""

    def conversions(self, para: Paragraph) -> Iterator[Finding]:
        """The edits in para that a book-wide finding of this checker (Op.CONVERT_QUOTES) stands for."""
        return iter(())

    def ignore_word(self, para: Paragraph, f: Finding) -> Optional[str]:
        """The word 'ignore' would remember for this finding; None: it can't be ignored."""
        return None

    def check(self, para: Paragraph) -> Iterator[Finding]:
        raise NotImplementedError

    def finish(self, cfg: Config) -> None:
        """Optional, after the last paragraph (e.g. to add a warning)."""


REGISTRY: list[type[Checker]] = []


def register(cls: type[Checker]) -> type[Checker]:
    """Class decorator: add a checker to the registry."""
    REGISTRY.append(cls)
    return cls


class RegexChecker(Checker):
    """A checker built on one regex. fix(m, para) returns (replacement, group[, default]), or None to skip.
    Matches run on para.visible (stray zero-width characters left out), so fix() should read m.string."""

    rx: re.Pattern
    sees_hidden = False  # True: match on the raw text (checks that look for invisible characters)

    def fix(self, m: re.Match, para: Paragraph) -> Optional[tuple]:
        raise NotImplementedError

    def check(self, para: Paragraph) -> Iterator[Finding]:
        text, keep = (para.text, None) if self.sees_hidden else para.visible
        for m in self.rx.finditer(text):
            r = self.fix(m, para)
            if r is None or r[0] == m.group(0):
                continue
            s, e = span_back(keep, m.start(), m.end(), len(para.text))
            yield Finding(s, e, r[0], r[1], self.title, default=r[2] if len(r) > 2 else None)


WS = "Whitespace & paragraph alignment"


TYPO = "Typography & punctuation"


OCR = "OCR / conversion artifacts"


SPELL = "Spelling"


GRAMMAR = "Grammar & style (LanguageTool)"


INJECT = "Injected watermarks & obfuscated text"


PACKAGE = "Package metadata"


TITLES = "Titles & chapters"


RULES = "Your rules"


PROOF = "Proofreading"


SECTION_ORDER = [RULES, PROOF, INJECT, WS, TYPO, OCR, TITLES, PACKAGE, SPELL, GRAMMAR]
