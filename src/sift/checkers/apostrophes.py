"""Words with an apostrophe where English doesn't put one: 'Cassia'a', 'w'as', 'I'llbe'.
The spell check leaves every word with an apostrophe to this module."""

from __future__ import annotations

import re
from collections import Counter
from typing import Iterator, Optional

from sift.checkers.base import SPELL, Checker, register
from sift.checkers.spelling import ignore_form
from sift.clean.issues import Finding
from sift.common.textutil import DASHES, span_back
from sift.epub.book import Paragraph

ENDINGS = ("ll", "re", "ve", "s", "t", "d", "m")  # what normally follows the apostrophe
SLIPS = {"v": "ve", "l": "ll", "il": "ll", "r": "re"}  # 'would'v', 'I'Il'
# after these, a garbled ending has only one reading
SURE_HEADS = {"i", "you", "he", "she", "it", "we", "they", "would", "could", "should"}
FINE = {"ma'am", "hold'em", "cap'n", "ne'er", "e'er", "o'er"}
OPENS = re.compile(r"(?<!\w)['‘](?=\w)")  # a single quote that opens: 'Demon
CLOSES = re.compile(r"(?<=[^\s'‘])['’](?!\w)")  # and one that closes: King'


@register
class OddApostrophe(Checker):
    """Ticked: 'a or a missing space where the book has the real 's, and clear slips after SURE_HEADS."""

    id, section, title, languages = "odd_apostrophe", SPELL, "Unusual apostrophe", {"en"}
    default_selected = False
    # one apostrophe, not before a normal ending; the lookarounds keep the search cheap
    rx = re.compile(rf"(?<![\w'’])[^\W\d_]+['’](?!(?i:{'|'.join(ENDINGS)})(?![\w'’]))[^\W\d_]+(?![\w'’])")
    REPEATS = 3  # a form this frequent is how the book spells it: a name, dialect
    OWNED = 2  # times 'Name's' must appear to tick 'Name'a' or 'Name'sword''

    def prepare(self, book, cfg):
        self.spell = cfg.spell if cfg.spelling else None  # without it, only the 'a rule
        self.ignore = cfg.ignore
        self.forms: Counter[str] = Counter()
        stems: set[str] = set()
        texts = [p.visible[0] for p in book.paragraphs()]
        for text in texts:
            if "'" in text or "’" in text:
                for m in self.rx.finditer(text):
                    head, tail = self._split(m.group())
                    self.forms[ignore_form(m.group())] += 1
                    if tail == "a" or (tail[0] == "s" and len(tail) > 3):
                        stems.add(head)
        self.owned: Counter[str] = Counter()
        if stems:
            owners = re.compile(rf"(?<![\w'’])({'|'.join(stems)})['’]s(?![\w'’])")
            self.owned.update(m.group(1) for t in texts for m in owners.finditer(t))

    def ignore_word(self, para: Paragraph, f: Finding) -> str:
        """The whole word, since a finding covers only the letters that change."""
        text, keep = para.visible
        for m in self.rx.finditer(text):
            s, e = span_back(keep, m.start(), m.end(), len(para.text))
            if s <= f.start < e:
                return m.group()
        return para.text[f.start : f.end]

    def check(self, para: Paragraph) -> Iterator[Finding]:
        if not self.forms:
            return
        text, keep = para.visible
        for m in self.rx.finditer(text):
            word = m.group()
            form = ignore_form(word)
            if form in self.ignore or form in FINE or self.forms[form] >= self.REPEATS:
                continue
            mark = "’" if "’" in word else "'"
            judged = self._judge(*self._split(word), mark, text[: m.start()], text[m.end() :])
            if judged is None or (
                self._split(word)[1].lower() in SLIPS and text[m.end() : m.end() + 1] in (*DASHES, "…")
            ):
                continue  # 'I would'v\u2014': speech cut off
            fixed, default = judged
            start, end, new = 0, len(word), None
            if fixed is not None:
                start, end, new = _changed(word, fixed)
            s, e = span_back(keep, m.start() + start, m.start() + end, len(para.text))
            key = f"'{word}' → '{fixed}'" if fixed else f"'{word}'"
            hint = f"Press i to ignore “{word}” (a name, dialect), e to type a fix."
            yield Finding(s, e, new, key, hint, default=default)

    @staticmethod
    def _split(word: str) -> tuple[str, str]:
        head, tail = word.replace("’", "'").split("'")
        return head, tail

    def _judge(self, head: str, tail: str, mark: str, before: str, after: str) -> Optional[tuple[Optional[str], bool]]:
        """(the fixed word or None, ticked), or None if the word is fine."""
        if tail == "a" and len(head) >= 2:
            owned, capital = self.owned[head] >= self.OWNED, head[0].isupper()
            if not (owned or capital):
                return None  # 'y'a', 'kind'a': dialect
            return f"{head}{mark}s", owned and capital
        if self.spell is None:
            return None
        known, sure = self.spell.known, head.lower() in SURE_HEADS
        if tail.lower() in SLIPS:
            return f"{head}{mark}{SLIPS[tail.lower()]}", sure and tail in ("Il", "v")  # 'I'Il', 'would'v'
        if len(head) == 1 and head.lower() not in "iw":
            return None  # 'O'Valley', 'd'état', 'N'Gai', 'C'mon'
        if tail[1:].lower() in ENDINGS and known((head + tail[0]).lower()):
            return f"{head}{tail[0]}{mark}{tail[1:]}", sure  # 'i'ts'
        joined = head + tail
        if (len(joined) >= 4 or head.lower() == "w") and known(joined.lower()):
            return joined, False  # 'w'as', 'gen'ius'
        for end in ENDINGS:
            rest = tail[len(end) :]
            if tail.startswith(end) and len(rest) >= 2 and known(rest.lower()):
                owned = end == "s" and len(rest) >= 4 and (self.owned[head] >= self.OWNED or known(head.lower()))
                return f"{head}{mark}{end} {rest}", sure or owned  # 'I'llbe', 'group'sinfluence'
        pair = head.lower() != tail.lower() and len(head) >= 2 and len(tail) >= 2  # not 'En'en'
        if tail in ("I", "A") or (pair and known(tail.lower()) and known(head.lower())):
            return _spaced_quote(head, tail, mark, before, after), False
        return None, False


def _spaced_quote(head: str, tail: str, mark: str, before: str, after: str) -> Optional[str]:
    """A quote mark missing its space: which side, going by the paragraph's other quotes."""
    opened = max((m.end() for m in OPENS.finditer(before)), default=-1)
    if opened > max((m.end() for m in CLOSES.finditer(before)), default=-1):
        return f"{head}{mark} {tail}"  # 'Eating Rat'is: it closes the quote open before it
    closing, opening = CLOSES.search(after), OPENS.search(after)
    if closing and not (opening and opening.start() < closing.start()):
        return f"{head} {'‘' if mark == '’' else mark}{tail}"  # story'Demon King': it opens one
    return None


def _changed(word: str, fixed: str) -> tuple[int, int, str]:
    """The smallest edit turning word into fixed (start, end, new text), never an empty span, so the
    other letters (and the apostrophe's shape) are left to other fixes."""
    start = 0
    while start < min(len(word), len(fixed)) and word[start] == fixed[start]:
        start += 1
    tail = 0
    while tail < min(len(word), len(fixed)) - start and word[-1 - tail] == fixed[-1 - tail]:
        tail += 1
    end, new_end = len(word) - tail, len(fixed) - tail
    if end == start:  # an insertion: take a neighbouring letter with it
        if end < len(word):
            end, new_end = end + 1, new_end + 1
        else:
            start -= 1
    return start, end, fixed[start:new_end]
