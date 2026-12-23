"""Offline spell check that learns names, sounds and jargon from the book itself."""

from __future__ import annotations

import bisect
import itertools
import re
from collections import Counter, defaultdict
from functools import partial
from typing import Callable, Iterable, Optional

from sift.checkers.base import SPELL, Checker, RegexChecker, register
from sift.checkers.wordlists import (
    BRITISH_SWAPS,
    BRITISH_WORDS,
    CLOSED_CLASS,
    ELISION_RX,
    ELONGATED_RX,
    FOREIGN_PIECES,
    INTERJECTIONS,
    OCR_SWAPS,
    PREFIXES,
    ROMAN_RX,
    SUFFIXES,
    SYLLABLE_RX,
    TITLES,
)
from sift.clean.issues import Finding
from sift.common.config import Config
from sift.common.textutil import DASHES, EM_DASH, INVISIBLE_RX, LOOKBACK, WORD_RX, at_sentence_start, edits1, fold
from sift.epub.book import EpubBook, Paragraph

URLISH_TAIL = re.compile(r"(?:://|www\.|\.\w+/)\S*$")  # 'site.com/x' just before a word
UK_RE_RX = re.compile(r"^(.*[^aeiou])re(s|d)?$")
LETTERS_RX = re.compile(r"[^\W\d_]+")
SPACES_RX = re.compile("[ \u00a0]+")


def ignore_form(word: str) -> str:
    """How a flagged word is stored in the ignore list (the form the checker compares)."""
    return INVISIBLE_RX.sub("", word).replace("’", "'").replace("ʼ", "'").lower()


@register
class Spelling(Checker):
    """Offline spell check that tries hard not to flag names, dialect, jargon or foreign words."""

    id, section, title, default_selected = "spelling", SPELL, "Possible misspelling", False
    ON_PURPOSE_MIN = 30  # unknown words a chapter needs before it can count as misspelled on purpose
    on_purpose: set[str] = set()  # words of chapters that misspell on purpose

    def ignore_word(self, para, f):
        return para.text[f.start : f.end]

    def _candidate(self, para: Paragraph, m: re.Match) -> Optional[tuple[str, int, int]]:
        """The word to check at match m, or None to skip it."""
        raw = m.group()
        norm = INVISIBLE_RX.sub("", raw).replace("’", "'").replace("ʼ", "'")
        end = m.end()
        if norm.lower().endswith("'s") and len(norm) > 3:
            norm, end = norm[:-2], end - 2  # possessive: check the stem
        if not norm.replace("'", "").isalpha():
            letters = "".join(c for c in norm if c.isalpha() or c == "'")
            end -= len(norm) - len(norm.rstrip("".join(set(norm) - set(letters))))
            norm = letters  # 'km²', 'meters²': drop superscripts/marks
        if "'" in norm or len(norm) < 3:
            return None  # contraction / dialect elision / too short
        if not norm.isascii() and any(ord(c) > 0x24F for c in norm):
            return None  # other alphabets: the lookalike-letter check owns these
        if norm.isupper() or norm[1:] != norm[1:].lower():
            return None  # ACRONYMS, SHOUTING, McAllister, iPhone
        t = para.text
        before = t[m.start() - 1] if m.start() else ""
        after = t[end : end + 3]
        if before == "’" or (before in ("'", "ʼ") and ELISION_RX.match(norm)):
            return None  # ’tis, ’twas, ’em, ’bout (apostrophe, not ‘quote)
        if before == "*" or after[:1] == "*":
            return None  # censored: 'f*cking', 'motherf*cking'
        if before in "./" and URLISH_TAIL.search(t, max(0, m.start() - LOOKBACK), m.start()):
            return None  # inside a URL: '.../reverend-insanity.html'
        if after == "://" or after[:1] == "@" or (after[:1] == "." and after[1:2].isalnum()):
            return None  # 'https://', 'bob@', 'bob.smith': an address, not a word
        if before == "." and m.start() >= 2 and t[m.start() - 2].isalnum():
            return None  # 'file.txt', 'example.co.uk': joined by a dot with no space
        if before == "-" or (after and after[0] in DASHES):
            return None  # part of a compound, or speech cut off with a dash
        if len(norm) <= 4 and (after[:1] == "…" or after == "..."):
            return None  # trailing-off speech: "The dwe…"
        if after[:1] in ("'", "’") and norm.lower().endswith("in") and self.spell.known(norm.lower() + "g"):
            return None  # g-dropping dialect: lookin', nothin'
        return norm, m.start(), end

    def _static_skip(self, lw: str) -> bool:
        """True for words that are always fine (known, ignored, sounds...)."""
        return bool(
            lw in self.ignore
            or lw in INTERJECTIONS
            or lw in FOREIGN_PIECES
            or ROMAN_RX.match(lw)
            or ELONGATED_RX.search(lw)
            or SYLLABLE_RX.match(lw)
            or self.spell.known(lw)
            or (not lw.isascii() and self.spell.known(fold(lw)))
            or self._british(lw)
        )

    def _british(self, lw: str) -> bool:
        """UK spellings are not typos: 'recognised', 'demeanour', 'metre', 'offence', 'travelled'."""
        known = self.spell.known
        if lw in BRITISH_WORDS:
            return True
        for uk, us in BRITISH_SWAPS:
            k = lw.find(uk)
            while k != -1:
                if known(lw[:k] + us + lw[k + len(uk) :]):
                    return True
                k = lw.find(uk, k + 1)
        m = UK_RE_RX.match(lw)  # metre, metres, centred, meagre, sabre
        return bool(m and known(m.group(1) + "er" + (m.group(2) or "")))

    def _derivable(self, lw: str, suggestion: Callable[[], Optional[str]]) -> bool:
        """Compound ('bloodred') or regular derivation ('spasming', 'unmoored') of known words.
        suggestion gives the dictionary's correction; it is slow, so only asked when needed."""
        known = self.spell.known
        for suf in ("s", "es"):  # plural of the book's own vocabulary
            if lw.endswith(suf) and self.book_lower.get(lw[: -len(suf)], 0) >= 2:
                return True
        for pre in PREFIXES:
            if lw.startswith(pre) and len(lw) - len(pre) >= 4 and known(lw[len(pre) :]):
                return True
        for suf in SUFFIXES:
            if lw.endswith(suf) and len(lw) - len(suf) >= 3:
                stem = lw[: -len(suf)]
                stems = {stem, stem + "e"}
                if len(stem) > 2 and stem[-1] == stem[-2]:
                    stems.add(stem[:-1])
                if stem.endswith("i"):
                    stems.add(stem[:-1] + "y")
                for st in stems:
                    if not known(st):
                        continue
                    sug = suggestion()  # 'transfering': the suggestion shares the stem, so it's a typo
                    if not (sug and sug != st and sug.startswith(st) and len(sug) >= len(lw)):
                        return True
        for i in range(3, len(lw) - 2):
            a, b = lw[:i], lw[i:]
            if max(len(a), len(b)) >= 4 and a not in CLOSED_CLASS and b not in CLOSED_CLASS and known(a) and known(b):
                return True
        return False

    def _split(self, lw: str) -> Optional[str]:
        """'couldhave' -> 'could have' (missing space next to a function word)."""
        for i in range(1, len(lw)):
            a, b = lw[:i], lw[i:]
            if (
                (a in CLOSED_CLASS or b in CLOSED_CLASS)
                and (len(a) > 1 or a in "ai")
                and len(b) > 1
                and self.spell.known(a)
                and self.spell.known(b)
            ):
                return f"{a} {b}"
        return None

    def _run_together(self, lw: str) -> Optional[str]:
        """'atthem' -> 'at them': a split sure enough to beat the dictionary's one word."""
        split = self._split(lw)
        if not split:
            return None
        a, b = split.split()
        if a in CLOSED_CLASS and b in CLOSED_CLASS:
            return split
        other = b if a in CLOSED_CLASS else a
        return split if len(other) >= 4 and self.book_lower.get(other, 0) >= 3 else None

    def _joins_neighbour(self, text: str, last: Optional[re.Match], s: int, e: int) -> bool:
        """True if the word and the one beside it make a known word: 'dr eam' is 'dream' split apart."""
        word = text[s:e]
        if last and not text[last.end() : s].strip(" \u00a0") and self.spell.known((last.group() + word).lower()):
            return True
        gap = SPACES_RX.match(text, e)
        nxt = WORD_RX.match(text, gap.end()) if gap else None
        return bool(nxt and self.spell.known((word + nxt.group()).lower()))

    def _ocr_suggest(self, lw: str) -> tuple[Optional[str], str]:
        """Prefer a common OCR misreading: 'leamed' -> 'learned'. Returns (word, what was misread)."""
        best, best_f, swap = None, -1, ""
        for seen, real in OCR_SWAPS:
            k = lw.find(seen)
            while k != -1:
                c = lw[:k] + real + lw[k + len(seen) :]
                if self.spell.known(c) and self.spell.freq(c) > best_f:
                    best, best_f, swap = c, self.spell.freq(c), f"{real} read as {seen}"
                k = lw.find(seen, k + 1)
        return best, swap

    def _book_suggest(self, lw: str, tot: int) -> Optional[str]:
        """Prefer a near-identical word the book itself uses a lot ('npehis' -> 'Nephis')."""
        best: Optional[tuple[str, int]] = None
        for c in edits1(lw):
            if lw.startswith(c) or c.startswith(lw):
                continue  # 'wyverns' vs 'wyvern': inflection, not a typo
            n = self.book_lower.get(c, 0)
            if n >= max(10, 5 * tot) and (best is None or n > best[1]):
                best = (c, n)
        return self.names.get(best[0], best[0]) if best else None

    def _swapped(self, lw: str) -> Optional[str]:
        """'labirynth' -> 'labyrinth': the most used book word two swapped letters away."""
        if len(lw) < 6:
            return None  # short words are a swap apart too often
        best, most = None, 19
        for i, j in itertools.combinations(range(len(lw)), 2):
            if lw[i] != lw[j]:
                c = lw[:i] + lw[j] + lw[i + 1 : j] + lw[i] + lw[j + 1 :]
                if self.book_lower.get(c, 0) > most:
                    best, most = c, self.book_lower[c]
        return best

    def _fine_words(self, raw_counts: Counter[str], skip: dict[str, bool]) -> set[str]:
        """Words that never need counting: too short, ALL CAPS, MixedCase or known.
        _candidate and _static_skip skip these wherever they appear."""
        fine = set()
        for w in raw_counts:
            if not (w.isascii() and w.isalpha()):
                continue
            if len(w) < 3 or w.isupper() or w[1:] != w[1:].lower():
                fine.add(w)
                continue
            lw = w.lower()
            if lw not in skip:
                skip[lw] = self._static_skip(lw)
            if skip[lw]:
                fine.add(w)
        return fine

    def prepare(self, book, cfg):
        # word -> (suggestion, hint, group key or None, selected by default)
        self.flag: dict[str, tuple[Optional[str], str, Optional[str], bool]] = {}
        self.enabled = cfg.spelling and cfg.spell is not None
        if not self.enabled:
            return
        self.spell, self.ignore = cfg.spell, cfg.ignore
        raw_counts = self._count_words(book)
        stats, doc_words, doc_unknown = self._word_stats(book, raw_counts)
        for lw, st in stats.items():
            self._judge(lw, st, cfg)
        docs = self._misspelled_on_purpose(doc_words, doc_unknown)
        # their words are deliberate wherever they appear (the narrator slips back later)
        self.on_purpose = {lw for h in docs for lw in doc_unknown[h] if lw in self.flag and not self.flag[lw][3]}
        shorts = [d.short for d in book.docs if d.href in docs]
        self.on_purpose_key = f"misspelled on purpose, as in {shorts[0]}" if shorts else ""

    def _count_words(self, book: EpubBook) -> Counter[str]:
        """Count every word (as written), and learn the book's names. Returns the raw counts."""
        raw_counts: Counter[str] = Counter()
        for p in book.paragraphs():
            raw_counts.update(WORD_RX.findall(p.text))
        self.book_lower: Counter[str] = Counter()
        for w, c in raw_counts.items():
            self.book_lower[w.lower()] += c
        # names: frequent and nearly always Capitalized ('Sunny', not 'sunny')
        self.names = {
            w.lower(): w
            for w, c in raw_counts.items()
            if c >= 20 and w[:1].isupper() and w[1:].islower() and c >= 0.8 * self.book_lower[w.lower()]
        }
        return raw_counts

    def _word_stats(
        self, book: EpubBook, raw_counts: Counter[str]
    ) -> tuple[dict[str, list[int]], Counter[str], dict[str, Counter[str]]]:
        """How each unknown word is used, plus words and unknown words per chapter (the hot loop)."""
        # Per word: [total, mid-sentence, mid-sentence capitalized, italic/foreign,
        #            after a title like 'Mr.', used like a sound ('Guh.'), joins the word beside it]
        stats: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0, 0, 0, 0, 0])
        skip: dict[str, bool] = {}
        fine = self._fine_words(raw_counts, skip)
        doc_words: Counter[str] = Counter()  # words per chapter, and unknown ones per chapter below
        doc_unknown: dict[str, Counter[str]] = defaultdict(Counter)
        for p in book.paragraphs():
            prev: Optional[re.Match] = None
            n = 0
            short: Optional[bool] = None  # paragraph of 4 words or fewer; worked out once (one-<p> chapters)
            for m in WORD_RX.finditer(p.text):
                n += 1
                last, prev = prev, m
                if m.group() in fine:
                    continue  # fast path: most words, one set lookup
                c = self._candidate(p, m)
                if not c:
                    continue
                word, s, _ = c
                lw = word.lower()
                if lw not in skip:
                    skip[lw] = self._static_skip(lw)
                if skip[lw]:
                    continue  # known/ignored words: no stats needed
                doc_unknown[p.doc.href][lw] += 1
                after_title = (
                    last is not None
                    and last.group().lower() in TITLES
                    and m.start() > last.end()
                    and not p.text[last.end() : m.start()].strip(". \u00a0")
                )
                st = stats[lw]
                st[0] += 1
                if p.flags_at(s):
                    st[3] += 1
                if not at_sentence_start(p.text, s):
                    st[1] += 1
                    st[2] += word[0].isupper()
                if after_title and word[0].isupper():
                    st[4] += 1
                nxt = p.text[c[2] : c[2] + 3].lstrip(" \u00a0")
                around = LETTERS_RX.findall(p.text[max(0, s - 20) : c[2] + 20].lower())
                sound = nxt[:1] in ("!", "…", EM_DASH, "~") or nxt.startswith("..") or around.count(lw) >= 2
                if not sound and short is None:
                    short = len(p.text.split()) <= 4
                if sound or short:
                    st[5] += 1
                if self._joins_neighbour(p.text, last, s, c[2]):
                    st[6] += 1
            doc_words[p.doc.href] += n
        return stats, doc_words, doc_unknown

    def _judge(self, lw: str, st: list[int], cfg: Config) -> None:
        """Decide whether one unknown word is flagged, with what suggestion and hint (in self.flag)."""
        tot, mid, caps, styled, titled, sound, joined = st
        if sound / tot >= 0.5:
            return  # interjection/onomatopoeia: 'Guh.', 'Piak piak!'
        if titled or (mid and caps / mid >= 0.5) or (not mid and tot >= 2):
            # A name. Skip it, unless it is a rare near-copy of a common name (a typo).
            plural = lw[:-1] in self.names or (lw.endswith("es") and lw[:-2] in self.names)
            if tot <= 2 and lw not in self.names and not plural:  # 'the Morettis' is no typo
                near = [n for n in edits1(lw) if n in self.names]
                if near:
                    best = max(near, key=lambda n: self.book_lower[n])
                    name = self.names[best]
                    self.flag[lw] = (
                        name,
                        f"seen {tot}×; looks like a misspelling of the name “{name}” (used {self.book_lower[best]}×)",
                        None,
                        False,
                    )
                elif c := self._swapped(lw):
                    name = self.names.get(c, c)
                    hint = f"seen {tot}×; two letters swapped from “{name}” (used {self.book_lower[c]}×)"
                    self.flag[lw] = (name, hint, None, False)
            return
        if styled == tot:
            return  # always italic / other lang: foreign word, ship, title
        dict_sug = partial(self.spell.suggest, lw)  # cached per word; often not needed at all
        ocr_sug, swap = self._ocr_suggest(lw)
        if not ocr_sug and self._derivable(lw, dict_sug):
            return  # 'bloodred', 'datapad', 'spasming', 'unmoored'
        book_sug = self._book_suggest(lw, tot)
        split = None if ocr_sug or book_sug else self._run_together(lw)
        sug = ocr_sug or book_sug or split or dict_sug() or self._split(lw)
        from_book = sug is not None and sug == book_sug
        if (
            cfg.spell_freq_ignore
            and tot >= cfg.spell_freq_ignore
            and not from_book
            and not split  # two words are never "used" by the book as one
            and self.book_lower.get((sug or "").lower(), 0) < 10 * tot
        ):
            return  # recurring term the book never 'corrects': jargon
        hint = f"seen {tot}×"
        if from_book and sug:
            hint += f"; the book uses “{sug}” {self.book_lower[sug.lower()]}×"
        elif mid:
            hint += f", lowercase mid-sentence {mid - caps}/{mid}"
        else:
            hint += ", only at a sentence start (could be a name)"
        if joined:  # replacing the fragment alone can't mend it: 'b orn' is not 'b om'
            self.flag[lw] = (None, hint + "; may be part of a word split by a space", None, False)
            return
        if ocr_sug and sug == ocr_sug and swap in ("rn read as m", "m read as rn") and mid and not caps:
            # 'indiscemibly': an unknown word one rn/m misreading away from a real one, seen in
            # lowercase mid-sentence ('Comy tun lareon!' at a sentence start could be anything)
            self.flag[lw] = (sug, hint + f"; likely an OCR misreading ({swap})", None, True)
            return
        self.flag[lw] = (sug, hint, None, False)

    def _misspelled_on_purpose(self, doc_words: Counter[str], doc_unknown: dict[str, Counter[str]]) -> set[str]:
        """Chapters with far more unknown words than the rest of the book: a narrator who spells
        badly on purpose (Flowers for Algernon)."""
        flagged = {
            h: sum(n for lw, n in c.items() if lw in self.flag and not self.flag[lw][3]) for h, c in doc_unknown.items()
        }
        total_flagged, total_words = sum(flagged.values()), sum(doc_words.values())
        found = set()
        for href, n in flagged.items():
            words = doc_words[href]
            rest = (total_flagged - n) / max(total_words - words, 1)
            if n >= self.ON_PURPOSE_MIN and n / max(words, 1) >= 0.02 and n / words >= 4 * rest:
                found.add(href)
        return found

    def check(self, para):
        flag = self.flag
        if not flag:
            return
        on_purpose = self.on_purpose
        for m in WORD_RX.finditer(para.text):
            lw = m.group().lower()
            if lw.isalpha() and lw not in flag:
                continue  # fast path: plain word, not flagged
            c = self._candidate(para, m)
            if not c or c[0].lower() not in flag:
                continue
            word, s, e = c
            sug, hint, key, default = flag[word.lower()]
            if not sug:
                r = None
            elif sug[0].isupper() or not word[0].isupper():
                r = sug  # names keep their own capitalization
            else:
                r = sug[:1].upper() + sug[1:]
            msg = (
                f"Unknown word “{word}”" + (f" → “{r}”" if r else "") + f" ({hint}). "
                "Press i to ignore it (names, invented words), e to type a fix."
            )
            if word.lower() in on_purpose:
                key = self.on_purpose_key
            yield Finding(s, e, r, key or word.lower(), msg, default=default)


WORDS_RX = re.compile(r"\b[A-Za-z][a-z]*\b")  # 'Rudger', 'then', "Rudger's" (\b: 3x faster than a lookbehind)
PARA_SEP = "\x00\n"  # joins paragraphs: rfind finds it, and at_sentence_start sees a new line


def mid_sentence_share(text: str, starts: list[int], sample: int = 200) -> float:
    """How often a word is not the first of its sentence, from up to `sample` uses spread over the book."""
    picked = starts[:: max(1, len(starts) // sample)]
    return sum(not at_sentence_start(text, i) for i in picked) / len(picked)


_counted: dict[str, tuple] = {}  # NameVariants leaves its word counts here; SwappedLetters (next) takes them


def counted_words(book: EpubBook) -> tuple[list[Paragraph], str, Counter[str]]:
    """The book's paragraphs, their joined text and word counts: NameVariants' if it just made them."""
    got = _counted.pop("words", None)
    if got and got[0] is book:
        return got[1], got[2], got[3]
    paras = list(book.paragraphs())
    text = PARA_SEP.join(p.text for p in paras)
    return paras, text, Counter(WORDS_RX.findall(text))  # one pass, both cases ('Rose' and 'rose')


def paras_holding(rx: re.Pattern, text: str, paras: list[Paragraph]) -> dict[str, list[Paragraph]]:
    """For each word rx finds in the joined text, the paragraphs it is in (rx should match rarely)."""
    starts = list(itertools.accumulate((len(p.text) + len(PARA_SEP) for p in paras[:-1]), initial=0))
    found: dict[str, list[Paragraph]] = defaultdict(list)
    for m in rx.finditer(text):
        found[m.group()].append(paras[bisect.bisect_right(starts, m.start()) - 1])
    return found


def words_rx(words: Iterable[str]) -> re.Pattern:
    """Any of these words, whole (longest first, so 'Leona' isn't read as 'Leon')."""
    return re.compile(r"\b(?:" + "|".join(sorted(words, key=len, reverse=True)) + r")\b")


def names_by_gap(names: dict[str, int]) -> dict[tuple[int, str], list[str]]:
    """Each name with one letter taken out, keyed (position, rest); also (-1, rest) for an inside letter."""
    gaps: dict[tuple[int, str], list[str]] = defaultdict(list)
    for name in names:
        for i in range(len(name)):
            rest = name[:i] + name[i + 1 :]
            gaps[(i, rest)].append(name)
            if 0 < i < len(name) - 1:
                gaps[(-1, rest)].append(name)
    return gaps


def one_letter_apart(rare: str, names: dict[str, int], gaps: dict[tuple[int, str], list[str]]) -> set[str]:
    """Names one changed, extra, missing or swapped letter away from rare. A letter added or lost at
    either end doesn't count: 'Leo' and 'Leona', 'Ann' and 'Anna' are usually two people."""
    near = set(gaps.get((-1, rare), ()))  # one letter missing inside: 'Hans' / 'Hanis'
    for i in range(len(rare)):
        rest = rare[:i] + rare[i + 1 :]
        near.update(gaps.get((i, rest), ()))  # one letter changed: 'Ludger' / 'Rudger'
        if 0 < i < len(rare) - 1:
            near.add(rest)  # one letter extra inside
        if i < len(rare) - 1:
            near.add(rare[:i] + rare[i + 1] + rare[i] + rare[i + 2 :])  # two letters swapped
    return {n for n in near if n in names and n != rare}


@register
class NameVariants(RegexChecker):
    """A name spelled two ways: 'Ludger' twice in a book that says 'Rudger' 18,000 times. Listed with
    both counts, never ticked: two people can have names a letter apart, and that is the reader's call."""

    id, section, title, languages = "name_variant", SPELL, "Name spelled two ways", {"en"}
    default_selected = False
    priority = 5  # one entry here, not a second one under 'Possible misspelling'
    MIN_COMMON, MAX_RARE, RATIO = 20, 30, 20  # the usual name, the odd one, and how much more usual

    def prepare(self, book, cfg):
        self.pairs: dict[str, str] = {}
        self.hits: set[int] = set()  # ids of the paragraphs holding a rare spelling: check() skips the rest
        _counted.clear()  # never hand on counts from an earlier scan
        paras, text, self.words = counted_words(book)
        _counted["words"] = (book, paras, text, self.words)
        self.counts = counts = Counter({w: n for w, n in self.words.items() if w[0].isupper() and len(w) > 1})
        common = {w: n for w, n in counts.items() if n >= self.MIN_COMMON}
        if not common:
            return
        spell = cfg.spell if cfg.spelling else None
        gaps = names_by_gap(common)
        for rare, n in counts.items():
            if n > self.MAX_RARE or len(rare) < 4 or rare in common or (spell and spell.known(rare.lower())):
                continue  # a dictionary word ('Rose' beside 'Rosa') is a word, not a slip
            near = [c for c in one_letter_apart(rare, common, gaps) if counts[c] >= self.RATIO * n]
            if near:
                self.pairs[rare] = max(near, key=counts.__getitem__)
        if self.pairs:
            self._drop_unlikely(text, paras)
        if self.pairs:
            self.rx = words_rx(self.pairs)

    def _drop_unlikely(self, text: str, paras: list[Paragraph]) -> None:
        """Keep a pair only if both are names (capitalised, also mid-sentence) and never meet in one paragraph."""
        lower, counts = self.words, self.counts
        self.pairs = {
            r: c for r, c in self.pairs.items() if not lower[r.lower()] and lower[c.lower()] < 0.2 * counts[c]
        }
        at: dict[str, list[int]] = defaultdict(list)  # a name turns up mid-sentence; 'Hmm', 'Clank' start lines
        for m in words_rx(set(self.pairs.values())).finditer(text) if self.pairs else ():
            at[m.group()].append(m.start())
        mid = {c: mid_sentence_share(text, where) for c, where in at.items()}
        self.pairs = {r: c for r, c in self.pairs.items() if mid.get(c, 0) >= 0.3}
        found = paras_holding(words_rx(self.pairs), text, paras) if self.pairs else {}
        for rare, where in found.items():
            usual = re.compile(rf"\b{self.pairs[rare]}\b")
            if any(usual.search(p.text) for p in where):
                del self.pairs[rare]  # 'Leo and Leon' in one paragraph: two people
            else:
                self.hits.update(id(p) for p in where)

    def check(self, para):
        if id(para) in self.hits:  # only filled when there are pairs (and so self.rx)
            yield from super().check(para)

    def fix(self, m, para):
        rare = m.group()
        common = self.pairs[rare]
        return common, f"“{rare}” {self.counts[rare]}× or “{common}” {self.counts[common]}×", False


PREV_TOKEN_RX = re.compile(r"([A-Za-z]+(?:['’][A-Za-z]+)*|[^\s\x00])\s*$")  # the word or mark before
NEXT_TOKEN_RX = re.compile(r"[^\S\n\x00]*([A-Za-z]+(?:['’][A-Za-z]+)*|[^\s\x00])")  # the word or mark after


def neighbours(text: str, s: int, e: int) -> tuple[str, str]:
    """The word or mark just before and just after text[s:e], lowercased ('' at a paragraph's edge)."""
    before = PREV_TOKEN_RX.search(text[max(0, s - 40) : s].rsplit("\x00", 1)[-1])
    after = NEXT_TOKEN_RX.match(text, e)
    return (before.group(1).lower() if before else ""), (after.group(1).lower() if after else "")


def swaps(word: str) -> set[str]:
    """word with two neighbouring letters swapped ('salve' -> 'slave', 'aslve', ...)."""
    return {word[:i] + word[i + 1] + word[i] + word[i + 2 :] for i in range(len(word) - 1) if word[i] != word[i + 1]}


def forms(word: str) -> set[str]:
    """Other forms of word ('bets' -> 'bet', 'clam' -> 'clams'): if the book uses one, the word is its own."""
    out = {word + "s", word + "es", word + "d", word + "ed", word + "ing", word + "ly"}
    if word.endswith("s"):
        out.add(word[:-1])
    if word.endswith("es"):
        out.add(word[:-2])
    if word.endswith("e"):
        out.add(word[:-1] + "ing")
    if word.endswith("ly"):
        out.add(word[:-2])
    return out


@register
class SwappedLetters(RegexChecker):
    """A real word with two letters swapped: 'ended up a salve' in a book that says 'slave' 131 times.
    The dictionary knows 'salve', so the spell check can't see it. Listed with both counts, never ticked."""

    id, section, title, languages = "swapped_letters", SPELL, "Letters swapped into another word", {"en"}
    default_selected = False
    MAX_RARE, MIN_COMMON, RATIO, ENGLISH_RATIO = 3, 20, 20, 10  # the slip, the usual word, how much more usual

    def prepare(self, book, cfg):
        paras, text, words = counted_words(book)
        self.pairs: dict[str, str] = {}
        self.hits: set[int] = set()  # ids of the paragraphs holding a rare word: check() skips the rest
        spell = cfg.spell if cfg.spelling else None
        if spell is None:
            return  # needs the dictionary's word frequencies
        for rare, n in words.items():
            if n > self.MAX_RARE or len(rare) < 4 or not rare.islower() or not spell.freq(rare):
                continue  # unknown words are the spell check's
            near = [
                c
                for c in swaps(rare)
                if words[c] >= max(self.MIN_COMMON, self.RATIO * n)
                and spell.freq(c) >= self.ENGLISH_RATIO * spell.freq(rare)
            ]
            if near and not any(words[f] or words[f.capitalize()] for f in forms(rare)):
                self.pairs[rare] = max(near, key=words.__getitem__)
        if not self.pairs:
            return
        self.counts = words
        # the words seen just before and after each usual word: a slip sits where the usual word would
        self.before: dict[str, set[str]] = defaultdict(set)
        self.after: dict[str, set[str]] = defaultdict(set)
        slips = []
        for m in words_rx(set(self.pairs) | set(self.pairs.values())).finditer(text):  # one pass for both
            if m.group() in self.pairs:
                slips.append(m.start())
                continue
            prev, nxt = neighbours(text, m.start(), m.end())
            self.before[m.group()].add(prev)
            self.after[m.group()].add(nxt)
        self.rx = words_rx(self.pairs)
        self.hits = {id(paras[text.count("\x00", 0, i)]) for i in slips}  # few slips; XML text has no \x00

    def check(self, para):
        if id(para) in self.hits:  # only filled when there are pairs (and so self.rx)
            yield from super().check(para)

    def fix(self, m, para):
        rare = m.group()
        common = self.pairs[rare]
        prev, nxt = neighbours(m.string, m.start(), m.end())
        if prev not in self.before[common] or nxt not in self.after[common]:
            return None  # 'a healing salve': the book never says 'healing slave'
        return common, f"“{rare}” {self.counts[rare]}× or “{common}” {self.counts[common]}×", False
