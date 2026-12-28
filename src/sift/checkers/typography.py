"""Punctuation and typography: spacing around punctuation, repeated words,
ellipses, dashes and quote marks."""

from __future__ import annotations

import re
from collections import Counter
from typing import Iterator, Optional

from sift.checkers.base import TYPO, Checker, RegexChecker, register
from sift.checkers.wordlists import TITLES
from sift.clean.issues import Finding, Op
from sift.common.constants import SEPARATOR_RX, V_BREAK, V_OBJECT
from sift.common.textutil import DASHES, EM_DASH, EN_DASH, before, in_url, span_back
from sift.epub.book import Paragraph


@register
class SpaceBeforePunct(RegexChecker):
    """'word ,' -> 'word,'"""

    id, section, title, languages = "space_before", TYPO, "Space before punctuation", {"en"}
    rx = re.compile("(?<=[^\\W_])[ \u00a0]+(?=[,;:!?](?!\\w)|\\.(?![.\\w]|[ \u00a0]\\.))")

    def fix(self, m, para):
        if in_url(m.string, m.start()):
            return None
        return "", f"space before '{m.string[m.end()]}'"


@register
class MissingSpaceAfter(RegexChecker):
    """'end.Next' -> 'end. Next' (skips URLs)."""

    id, section, title = "space_after", TYPO, "Missing space after punctuation"
    rx = re.compile(r"(?<=[a-zß-öø-ÿ]{2})(?:[.!?;:](?=[A-Z][a-z])|,(?=[A-Za-z]{2}))")
    URLISH = re.compile(r"(https?://|www\.|@|\.(com|org|net|io|co|uk|gov|edu)\b)", re.I)

    def fix(self, m, para):
        t = m.string
        token_start = max(t.rfind(c, 0, m.start()) for c in " \n\u00a0") + 1
        token_end = len(t)
        for c in " \n\u00a0":
            k = t.find(c, m.end())
            if k != -1:
                token_end = min(token_end, k)
        if self.URLISH.search(t[token_start:token_end]):
            return None
        return m.group(0) + " ", f"missing space after '{m.group(0)}'"


@register
class RepeatedWord(Checker):
    """'the the' -> 'the'. Deliberate repeats are skipped or unselected."""

    id, section, title, languages = "repeat", TYPO, "Repeated word", {"en"}
    rx = re.compile(r"\b([^\W\d_]+)(\s+)(\1)\b", re.I)
    NEXT_WORD = re.compile(r"[,…\u2013\u2014]?\s+([^\W\d_]+)")  # 'this this, this': a stutter
    PREV_WORD = re.compile(r"([^\W\d_]+(?:['’][^\W\d_]*)?)[,…\u2013\u2014]?\s+$")  # "heaven's", "twins'"
    HYPHENS = "-\u2010\u2011"
    # correct as often as not
    MAYBE = {"her": "gave her her coat", "you": "told you you were right", "was": "all there was was noise"}
    SUBJECT = re.compile(r"""(?:^|[.!?…]["”’']*\s+)["“‘']*([^\W\d_]+)\s+$""")  # one word opens the sentence
    AFTER_TITLE = re.compile(r"""([^\W\d_]+)\.\s+["“‘']*[^\W\d_]+\s+$""")  # that '.' was 'Mr.'
    NOT_SUBJECTS = {"all", "how", "that", "what", "whatever", "when", "where", "which", "who", "whoever", "why"}
    # 'heaven's will will', 'Your will will pass': the noun, then the verb
    OWNERS = {"his", "her", "my", "your", "our", "their", "its", "the", "a", "free", "own", "whose"}
    # Repetitions that are usually deliberate (emphasis, sound, idiom, 'had had').
    OK = {
        "had",
        "that",
        "is",
        "do",
        "no",
        "yes",
        "very",
        "so",
        "ha",
        "ho",
        "he",
        "hee",
        "hah",
        "knock",
        "tut",
        "tsk",
        "far",
        "bye",
        "boo",
        "well",
        "now",
        "there",
        "night",
        "chop",
        "blah",
        "hush",
        "bang",
        "boom",
        "tick",
        "tock",
        "pom",
        "la",
        "da",
        "dum",
        "ding",
        "dong",
        "choo",
        "chug",
        "beep",
        "buzz",
        "yeah",
        "yay",
        "oh",
        "ah",
        "uh",
        "um",
        "mm",
        "hmm",
        "my",
        "dear",
        "really",
        "many",
        "more",
        "long",
        "round",
        "again",
        "bad",
        "pretty",
        "cha",
        "go",
        "come",
        "run",
        "please",
        "help",
        "wait",
        "stop",
        "faster",
        "higher",
        "out",
        "away",
        "on",
        "off",
        "never",
        "quick",
        "slowly",
        "okay",
        "ok",
        "hey",
        "hi",
        "shh",
        "ow",
        "ouch",
        "rah",
        "nah",
        "nope",
    }
    FUNCTION = {
        "the",
        "a",
        "an",
        "of",
        "to",
        "in",
        "and",
        "or",
        "for",
        "on",
        "at",
        "by",
        "with",
        "from",
        "as",
        "it",
        "was",
        "were",
        "be",
        "been",
        "are",
        "his",
        "her",
        "their",
        "its",
        "our",
        "your",
        "but",
        "if",
        "then",
        "than",
        "into",
        "onto",
        "about",
        "this",
        "these",
        "those",
        "which",
        "who",
        "whom",
        "when",
        "where",
        "will",
        "would",
        "could",
        "should",
        "have",
        "has",
        "not",
        "she",
        "they",
        "we",
        "him",
        "them",
        "me",
        "us",
        "you",
    }

    def prepare(self, book, cfg):
        self.pairs: Counter[str] = Counter()
        # the few paragraphs with a repeat: check() reuses these (matched on the visible text)
        self.found: dict[int, tuple[list[re.Match], Optional[list[int]]]] = {}
        for p in book.paragraphs():
            text, keep = p.visible
            ms = list(self.rx.finditer(text))
            if ms:
                self.found[id(p)] = (ms, keep)
                self.pairs.update(m.group(1).lower() for m in ms)

    def check(self, para):
        ms, keep = self.found.get(id(para), ((), None))
        n = len(para.text)
        for m in ms:
            w1, w2 = m.group(1), m.group(3)
            lw = w1.lower()
            if not self._eligible(m):
                continue
            if lw not in self.FUNCTION and self.pairs[lw] >= 2:
                continue  # 'crack crack', 'cough cough' recur: onomatopoeia
            s, e = span_back(keep, m.start(2), m.end(3), n)  # delete only the second copy
            default = lw in self.FUNCTION and not para.crosses_segments(*span_back(keep, m.start(), m.end(), n))
            if lw not in self.FUNCTION:
                key = f'"{lw} {lw}" (content word: may be deliberate)'
            elif w1.islower() and w2[0].isupper():
                key, default = f'"{w1} {w2}" (capitalized: may be a name or title)', False  # 'a A grade'
            elif lw in self.MAYBE and (lw != "was" or not self._was_typo(m)):
                key, default = f'"{lw} {lw}" (often right: "{self.MAYBE[lw]}")', False
            else:
                key = f'"{lw} {lw}"'
            if lw == "i":
                default = False  # 'I I' is often a written stutter
            yield Finding(s, e, "", key, "Remove the duplicated word", default=default)

    def _was_typo(self, m: re.Match) -> bool:
        """'It was was' is a typo; 'Whoever he was was gone' is English, so only a one-word subject counts."""
        text = before(m.string, m.start())
        first = self.SUBJECT.search(text)
        if not first or first.group(1).lower() in self.NOT_SUBJECTS:
            return False
        title = self.AFTER_TITLE.search(text)
        return not (title and title.group(1).lower() in TITLES)

    def _eligible(self, m: re.Match) -> bool:
        """False for repeats that are usually on purpose (m is a match on the visible text)."""
        t, w1, w2 = m.string, m.group(1), m.group(3)
        lw = w1.lower()
        if lw in self.OK or (len(w1) > 1 and w1[0].isupper() and w2[0].isupper()):
            return False  # deliberate repeats; Bora Bora, Sing Sing
        if (m.start() and t[m.start() - 1] in self.HYPHENS) or (m.end() < len(t) and t[m.end()] in self.HYPHENS):
            return False  # one word is part of a compound: 'each cave-in in the abyss'
        prev = self.PREV_WORD.search(before(t, m.start()))
        last = prev.group(1).lower() if prev else ""
        if lw == "will" and (last in self.OWNERS or last.endswith(("'s", "’s", "s'", "s’"))):
            return False  # the noun: 'heaven's will will make'
        nxt = self.NEXT_WORD.match(t, m.end())  # triples are chants and stutters: 'go go go', 'This, this this…'
        return not ((nxt and nxt.group(1).lower() == lw) or last == lw)


@register
class Ellipsis(RegexChecker):
    """'...' -> the single ellipsis character."""

    id, section, title = "ellipsis", TYPO, "Ellipsis normalization"
    rx = re.compile("(?<![.…])(?<![.…][ \u00a0])\\.(?:[ \u00a0]?\\.){2}(?![ \u00a0]?[.…])")

    def fix(self, m, para):
        if " " in m.group() or "\u00a0" in m.group():
            return "…", "spaced periods . . . → … (Chicago style is deliberate)", False
        return "…", "three periods → …"


@register
class DoubleHyphen(RegexChecker):
    """'--' -> em dash ('2--3' -> en dash)."""

    id, section, title = "dashes", TYPO, "Hyphens used as a dash"
    rx = re.compile(r"(?<![-<])-{2,3}(?![->])")  # not the arrows '-->' and '<--'

    def fix(self, m, para):
        t = m.string
        if SEPARATOR_RX.match(t):
            return None  # '-- -- --' scene-break line
        if m.start() and t[m.start() - 1].isdigit() and m.end() < len(t) and t[m.end()].isdigit():
            return EN_DASH, "double hyphen between numbers → en dash"
        return EM_DASH, "double hyphen → em dash"


@register
class DashSpacing(RegexChecker):
    """Spaced dashes ('a - b') -> closed em dash. Style choice, unselected."""

    id, section, title, default_selected = "dash_style", TYPO, "Dash spacing (style)", False
    # a spaced hyphen between words or punctuation (not digits: '3 - 2'), or 'word- Word' (never a line-break split)
    rx = re.compile(
        "(?<=\\S)[ \u00a0]+\u2014[ \u00a0]+(?=\\S)"
        '|(?<=[^\\W\\d_]|[.!?,"\u201d\u2019\u2026)]) - (?=[^\\W\\d_]|["\u201c\u2018(\u2026])'
        "|(?<=[a-z])- (?=[A-Z])"
    )

    def fix(self, m, para):
        if SEPARATOR_RX.match(m.string):
            return None
        return EM_DASH, "spaced em dash → closed" if EM_DASH in m.group() else "spaced hyphen → em dash"


@register
class StraightQuotes(Checker):
    """Straight quotes -> curly quotes. Pre-selected when most of the book is curly; in a straight-quote
    book the plain conversions are one book-wide choice, made into edits only when applied."""

    id, section, title, languages = "quotes", TYPO, "Straight quotes", {"en"}
    meta_ok = True  # titles and contents labels too, so they keep matching their chapters
    OPENERS = "([{“‘«"
    CLOSE_NEXT = ".,;:!?)]}…"
    # Words that legitimately start with an apostrophe ('Tis, 'em, '90s ...).
    ELISIONS = re.compile(
        r"(tis|twas|twere|twill|twould|em|cause|cos|coz|til|till|round|n|bout|nuff|"
        r"scuse|cept|fraid|gainst|neath|mongst|midst|tween|twixt|kay|sup|struth|s|"
        r"d|ll|re|ve)\b",
        re.I,
    )
    H_DROPS = re.compile(
        r"(ello|im|er|ave|ow|ome|appen|alf|ead|eck|ell|ere|is|it|e|old|ard|urry|"
        r"ouse|ungry|ands?|eart|igh|orse)\b",
        re.I,
    )

    majority_curly = True  # set by prepare(); a checker rebuilt from a saved scan never checks
    hint = "Smart-quote replacement (most of this book uses curly quotes)"
    anchor: Optional[Paragraph] = None
    BOOK_KEY = "change every straight quote to a curly one (a style choice)"

    def prepare(self, book, cfg):
        curly = straight = 0
        for p in book.paragraphs():
            curly += sum(p.text.count(c) for c in "“”‘’")
            straight += p.text.count('"') + p.text.count("'")
        self.majority_curly = curly >= straight
        self.straight = straight
        # A straight-quote book gets one choice for all of them (137,000 separate lines helped nobody)
        self.anchor = None if self.majority_curly else next(iter(book.paragraphs()), None)

    def conversions(self, para: Paragraph) -> Iterator[Finding]:
        """The plain straight-to-curly edits in para (what the book-wide choice applies)."""
        return self._findings(para, bulk=True)

    def check(self, para):
        if para is self.anchor:
            yield Finding(
                0,
                0,
                None,
                self.BOOK_KEY,
                f"This book uses straight quotes ({self.straight:,} of them). Tick this to change them all "
                "to curly quotes and apostrophes. Quotes next to numbers and other unclear ones are listed "
                "separately and stay as they are unless you tick them.",
                op=Op.CONVERT_QUOTES,
                default=False,
            )
        yield from self._findings(para, bulk=False)

    QUOTE = re.compile("[\"']")
    FEET = re.compile(r"\d['′]\s?\d{1,2}$")

    QUOTED_NUMBER = re.compile(r"'\d[^'\s]{0,10}'(?!\w)")  # 'Sealed Artifact '0-08'', not '90s
    CLOSE_AFTER = ".!?…,"
    SPACED_S = re.compile(r" '[sS](?![\w'’])")

    def _findings(self, para: Paragraph, bulk: bool) -> Iterator[Finding]:
        """With bulk, the plain straight-to-curly edits and space fixes; without, the ones listed one by one.
        Quotes are judged on the visible text: a zero-width character before one is not a space."""
        t, keep = para.visible
        for f in self._quotes(t, bulk):
            if keep is not None:
                s, e = span_back(keep, f.start, f.end, len(para.text))
                f = f._replace(start=s, end=e)
            yield f

    def _quotes(self, t: str, bulk: bool) -> Iterator[Finding]:
        listed = not bulk  # spacing fixes, ambiguous and unclear quotes
        plain = bulk or self.majority_curly  # straight-quote book: plain conversions are the book-wide choice
        doubles, total = 0, t.count('"')
        first, last = len(t) - len(t.lstrip()), len(t.rstrip()) - 1  # the text's first and last marks
        for m in self.QUOTE.finditer(t):
            i = m.start()
            c = m.group()
            doubles += c == '"'
            prev = t[i - 1] if i else V_BREAK
            nxt = t[i + 1] if i + 1 < len(t) else V_BREAK
            at_open = self._opens(prev, nxt)
            default = self.majority_curly
            if prev.isdigit():  # 5'10", 6' tall: primes, not quotes
                r, key = self._after_digit(t, i, c, nxt)
                if listed:
                    yield Finding(i, i + 1, r, key + " (ambiguous)", "Quote next to a number", default=False)
                continue
            edge = i == first < last  # opens the paragraph: a space after it is QuoteSpacing's
            found: Finding | tuple[str, str] | None
            if c == '"':
                closes = at_open and 0 < i == last  # the last mark closes (a space before it is QuoteSpacing's)
                if at_open and not closes and not edge and (nxt.isspace() or nxt == V_BREAK):
                    found = self._spaced_double(t, i, doubles, total, bulk)
                elif at_open and not closes:
                    found = "“", 'straight " → “ (opening)'
                else:
                    found = "”", 'straight " → ” (closing)'
            else:
                found = self._single(t, i, nxt, at_open, edge, bulk)
            if found is None or isinstance(found, Finding):  # a Finding is a tuple too: test it first
                if found:
                    yield found
                continue
            r, key = found
            if plain:
                yield Finding(i, i + 1, r, key, self.hint, default=default or bulk)

    def _opens(self, prev: str, nxt: str) -> bool:
        """Whether a quote between these two characters opens a quotation."""
        if prev in DASHES:
            return not (nxt.isspace() or nxt in self.CLOSE_NEXT)
        return prev.isspace() or prev in self.OPENERS or prev == V_OBJECT

    def _after_digit(self, t: str, i: int, c: str, nxt: str) -> tuple[str, str]:
        """A quote after a number: (replacement, group)."""
        if c == "'" and nxt.isalpha():
            r, key = "’", "apostrophe after a number ('80's')"
        elif c == '"' and self.FEET.search(t, max(0, i - 6), i):
            r, key = "″", "inch mark after feet ('5′10″')"
        elif c == "'" and (nxt.isdigit() or nxt.isspace() or nxt == V_BREAK):
            r, key = "′", "possible foot/minute mark after a number"
        elif c == '"':
            r, key = "”", "closing double quote after a number"
        else:
            r, key = "’", "closing single quote after a number"
        return r, key

    def _spaced_double(self, t: str, i: int, doubles: int, total: int, bulk: bool) -> Optional[Finding]:
        """A double quote with a space each side: which side it belongs to, if the pairing says."""
        j = i
        while j > 0 and t[j - 1] in " \u00a0":
            j -= 1
        if j and t[j - 1] in self.CLOSE_AFTER and doubles % 2 == 0 and total % 2 == 0:
            return Finding(  # 'me! " Klein shouted': the second quote of a pair closes
                j,
                i + 1,
                "”" if self.majority_curly or bulk else '"',
                "space before a closing quote",
                "The quote closes the one opened earlier in the paragraph; the space goes.",
            )
        k = i + 1
        while k < len(t) and t[k] in " \u00a0":
            k += 1
        if k < len(t) and (t[k].isalnum() or t[k] in ".…") and doubles % 2 and total % 2 == 0:
            return Finding(  # 'sigh. " Let him come': the first quote of a pair opens
                i,
                k,
                "“" if self.majority_curly or bulk else '"',
                "space after an opening quote",
                "The quote opens a pair closed later in the paragraph; the space goes.",
            )
        if bulk:
            return None
        return Finding(
            i,
            i + 1,
            None,
            'isolated " surrounded by spaces',
            "Can't tell whether this opens or closes a quotation.",
        )

    def _single(
        self, t: str, i: int, nxt: str, at_open: bool, edge: bool, bulk: bool
    ) -> Finding | tuple[str, str] | None:
        """A single quote: a finding to list, the plain (replacement, group), or nothing."""
        if at_open and (nxt.isalnum() or (edge and nxt in " \u00a0")):  # "' What the…'" opens
            if self.SPACED_S.match(t, i - 1) and i > 1 and t[i - 2].isalpha():
                r = "’" if self.majority_curly or bulk else "'"  # 'Mr. Fool 's hand'
                return Finding(i - 1, i + 1, r, "space before 's", "A possessive or 'it's' split by a space.")
            if nxt.isdigit() and self.QUOTED_NUMBER.match(t, i):
                r, key = "‘", "straight ' → ‘ (opening single quote)"
            elif nxt.isdigit() or self.ELISIONS.match(t, i + 1):
                r, key = "’", "straight ' → ’ (leading apostrophe: 'tis, 'em, '90s)"
            elif self.H_DROPS.match(t, i + 1):
                if bulk:
                    return None
                return Finding(
                    i, i + 1, "’", "straight ' → ’ (dropped h: 'ello / opening quote?)", self.hint, default=False
                )
            else:
                r, key = "‘", "straight ' → ‘ (opening single quote)"
        else:
            r, key = "’", "straight ' → ’ (apostrophe / closing)"
        return r, key


@register
class WrongApostrophe(RegexChecker):
    """Backticks or primes used as apostrophes."""

    id, section, title = "apostrophe", TYPO, "Wrong glyph used as apostrophe"
    rx = re.compile(r"(?<=[^\W\d_])[`´′‛](?=[^\W\d_])")

    def fix(self, m, para):
        return "’", f"'{m.group()}' used as apostrophe"
