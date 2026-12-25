"""Scanning and conversion leftovers: broken hyphenation, ligatures, stray characters,
OCR letter swaps, garbled encodings and paragraphs split mid-sentence."""

from __future__ import annotations

import re
from collections import Counter

from sift.checkers.base import OCR, Checker, RegexChecker, register
from sift.checkers.hidden_text import zero_width_spam
from sift.clean.issues import Finding, Op
from sift.common.textutil import EM_DASH, ZERO_WIDTH_RX, before, in_url, squash
from sift.epub.book import Paragraph
from sift.epub.xmlutil import join_target, local, special_context

MOJIBAKE_RX = re.compile("[À-ï][\u0080-\u009f]|[ÂÃ][\u00a0-¿]|(?:[Ð-ï][¡-¿]){2,}")
# 'à' is Ã plus a no-break space, often turned into a plain one: 'déjÃ  vu'
LOST_A_GRAVE_RX = re.compile("(?<=[a-zß-ÿ])\u00c3[ \u00a0]{2}(?=\\w)")


@register
class Mojibake(Checker):
    """UTF-8 text that was decoded as Latin-1/Windows-1252 somewhere ('cafÃ©')."""

    id, section, title, priority = "mojibake", OCR, "Garbled encoding (mojibake)", 25
    meta_ok = True

    def check(self, para):
        t = para.text
        if t.isascii():
            return
        lost = [m.span() for m in LOST_A_GRAVE_RX.finditer(t)]
        taken: list[tuple[int, int]] = []
        for s, e in lost:
            word, repair = s, "\u00e0 "
            while word > 0 and not t[word - 1].isspace():
                word -= 1
            if MOJIBAKE_RX.search(t, word, s):  # 'dÃ©jÃ  vu': repair the start of the word with it
                for enc in ("cp1252", "latin-1"):
                    try:
                        repair = t[word:s].encode(enc).decode("utf-8") + repair
                    except UnicodeError:
                        continue
                    s = word
                    break
            taken.append((s, e))
            yield Finding(s, e, repair, "repairable (a lost 'à')", f"“{t[s:e]}” → “{repair}”")
        last = -1
        for m in MOJIBAKE_RX.finditer(t):
            if m.start() < last or any(s <= m.start() < e for s, e in taken):
                continue
            s = m.start()
            while s > 0 and not t[s - 1].isspace():
                s -= 1
            e = m.end()
            while e < len(t) and not t[e].isspace():
                e += 1
            last = e
            bad = t[s:e]
            fixed = None
            for enc in ("cp1252", "latin-1"):
                try:
                    candidate = bad.encode(enc).decode("utf-8")
                except UnicodeError:
                    continue
                if candidate != bad:
                    fixed = candidate
                    break
            if fixed:
                yield Finding(s, e, fixed, "repairable (re-decoded as UTF-8)", f"“{bad}” → “{fixed}”")
            else:
                yield Finding(s, e, None, "unrecoverable (bytes were lost)", f"“{bad}” is garbled; fix by hand (e)")


@register
class BrokenHyphenation(RegexChecker):
    """'be- tween' from a line break: rejoin it, or use a dash."""

    id, section, title = "hyphenation", OCR, "Broken line-end hyphenation"
    rx = re.compile("\\b([^\\W\\d_]{2,})-[ \u00a0\t\r\n]+([a-zß-öø-ÿ][^\\W\\d_]+)\\b")
    SUSPENDED = {"and", "or", "nor", "to", "through", "thru", "versus", "vs", "but", "as"}
    DASH_NEXT = {
        "however",
        "though",
        "then",
        "the",
        "a",
        "an",
        "not",
        "no",
        "yes",
        "just",
        "maybe",
        "perhaps",
        "even",
        "still",
        "so",
        "yet",
        "that",
        "this",
        "which",
        "who",
        "it",
        "he",
        "she",
        "they",
        "we",
        "i",
        "you",
        "his",
        "her",
        "their",
        "my",
        "if",
        "when",
        "what",
        "because",
        "unless",
        "only",
    }
    WORD = re.compile(r"[^\W\d_]+(?:-[^\W\d_]+)*")
    # Prefixes that always take a hyphen: 'self- brewed' is 'self-brewed', never a dash.
    PREFIXES = {"self", "non", "half", "semi", "quasi", "pseudo", "anti", "ex", "all", "well", "ill"}

    def prepare(self, book, cfg):
        self.spell = cfg.spell
        self.ocr_like = True
        self.words: Counter[str] = Counter()
        self.hyph: Counter[str] = Counter()
        raw: Counter[str] = Counter()
        splits: list[str] = []  # 'be- tween' style matches, judged once all words are counted
        for p in book.paragraphs():
            raw.update(self.WORD.findall(p.text))  # Counter is fast; each distinct word is lowercased once below
            t = p.visible[0]
            if "- " in t or "-\u00a0" in t or "-\t" in t or "-\r" in t or "-\n" in t:
                splits.extend((m.group(1) + m.group(2)).lower() for m in self.rx.finditer(t))
        for w, n in raw.items():
            lw = w.lower()
            if "-" in lw:
                self.hyph[lw] += n
                for part in lw.split("-"):
                    self.words[part] += n
            else:
                self.words[lw] += n
        # Scans have many 'be- tween' splits; web novels use 'word- word' as a dash.
        total = len(splits)
        rejoinable = sum(bool(self.words[j] or (self.spell and self.spell.known(j))) for j in splits)
        self.ocr_like = total == 0 or (rejoinable >= 3 and rejoinable >= 0.3 * total)

    def fix(self, m, para):
        a, b = m.groups()
        la, lb = a.lower(), b.lower()
        if lb in self.SUSPENDED:
            return None  # "first- and second-class"
        if lb.startswith(la) or la.startswith(lb):
            return None  # stutter: "go- going", "wh- what"
        joined = la + lb
        if self.hyph[f"{la}-{lb}"] and not self.words[joined]:
            return f"{a}-{b}", "space after hyphen (hyphenated form used elsewhere in the book)"
        if self.words[joined]:
            return a + b, "split word rejoined (whole word appears elsewhere in the book)"
        if self.spell is not None and self.spell.known(joined):
            return a + b, "split word rejoined (dictionary match)"
        if lb in self.DASH_NEXT:
            return f"{a}{EM_DASH}{b}", "hyphen used as a dash (→ em dash)", False
        if la in self.PREFIXES:
            return f"{a}-{b}", f"space after the prefix '{la}-'"
        if self.spell is not None and self.spell.known(la) and self.spell.known(lb):
            if not self.ocr_like:
                return f"{a}{EM_DASH}{b}", "hyphen followed by a space (this book: probably a dash → em dash)", False
            return f"{a}-{b}", "hyphen followed by a space (compound, or a dash?)", False
        return a + b, "possible split word (not confirmed)", False


@register
class Ligatures(RegexChecker):
    """Ligature characters such as 'ﬁ' become plain letters."""

    id, section, title = "ligatures", OCR, "Ligature glyphs"
    meta_ok = True
    rx = re.compile("[\ufb00-\ufb06]")
    MAP = {"ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi", "ﬄ": "ffl", "ﬅ": "st", "ﬆ": "st"}

    def fix(self, m, para):
        return self.MAP[m.group()], f"'{m.group()}' → '{self.MAP[m.group()]}'"


@register
class StrayCharacters(RegexChecker):
    """Replacement characters, OCR line-break marks and invisible characters."""

    id, section, title = "stray", OCR, "Stray / invisible characters"
    meta_ok = True
    sees_hidden = True  # these are what it looks for
    rx = re.compile(
        "\ufffd|(?<=[A-Za-z])[\u200b\u2060](?=[A-Za-z])|(?<=.)\u034f|(?<=[^\u2013\u2014\u2026])\ufeff(?![\u2013\u2014\u2026])|(?<=[a-z])¬\\s*(?=[a-z])|\u00ad(?=\\s|$)",
        re.S,
    )

    def check(self, para):
        spam = zero_width_spam(para)
        for f in super().check(para):
            if not (spam and ZERO_WIDTH_RX.fullmatch(para.text[f.start : f.end])):
                yield f

    def fix(self, m, para):
        c = m.group()
        if c == "\ufffd":
            return "", "Unicode replacement character (�): text was lost here", False
        if c.startswith("¬"):
            return "", "OCR '¬' line-break marker"
        if c == "\u00ad":
            return "", "orphan soft hyphen"
        if c in "\ufeff\u034f":
            return "", f"invisible U+{ord(c):04X} in the middle of text"
        return "", f"invisible U+{ord(c[0]):04X} inside a word"


@register
class OcrLForI(Checker):
    """OCR read capital I as lowercase l: 'lsland' -> 'Island', 'ln' -> 'In'."""

    id, section, title, priority = "ocr_l_i", OCR, "Lowercase l instead of capital I", 15
    meta_ok = True
    RX = re.compile(r"(?<![\w'’-])l([b-df-hj-kmnp-tv-xz][^\W\d_]*)\b")
    TWO = {"ln": "In", "lt": "It", "lf": "If", "ls": "Is"}
    CONTRACTION = re.compile(r"(?<![\w'’-])l(['’](?:m|ve|ll|d))\b")  # "l'm sorry": no word starts so

    def prepare(self, book, cfg):
        self.spell = cfg.spell

    def check(self, para):
        for m in self.CONTRACTION.finditer(para.text):
            fixed = "I" + m.group(1)
            yield Finding(
                m.start(), m.end(), fixed, f"“{m.group()}” → “{fixed}”", "A lowercase l where only I makes sense"
            )
        for m in self.RX.finditer(para.text):
            w = m.group()
            if w in self.TWO:
                yield Finding(
                    m.start(),
                    m.end(),
                    self.TWO[w],
                    f"“{w}” → “{self.TWO[w]}”",
                    "A lone lowercase l-word that only makes sense with a capital I",
                )
            elif (
                len(w) >= 3
                and self.spell is not None
                and w == w.lower()
                and not self.spell.known(w)
                and self.spell.known("i" + w[1:])
            ):
                yield Finding(
                    m.start(),
                    m.end(),
                    "I" + w[1:],
                    "unknown word that becomes a real word with I",
                    f"“{w}” → “I{w[1:]}”",
                )


@register
class BracketForF(RegexChecker):
    """'[or the outpost' -> 'for the outpost': a bracket that never closes, read from an f."""

    id, section, title, default_selected = "ocr_bracket", OCR, "Opening bracket instead of f", False
    languages = {"en"}
    rx = re.compile(r"(?<![\w\[])\[([a-z]+)\b(?![^\]]*\])")

    def prepare(self, book, cfg):
        self.spell = cfg.spell

    def fix(self, m, para):
        word = "f" + m.group(1)
        if self.spell is None or not self.spell.known(word):
            return None
        return word, f"“{m.group()}” → “{word}”"


@register
class PeriodForComma(RegexChecker):
    """'fragments. instead, the' -> 'fragments, instead, the': a period before a lowercase joining word."""

    id, section, title, default_selected = "ocr_period", OCR, "Period instead of a comma", False
    languages = {"en"}
    rx = re.compile(r"(?<=[a-z]{3})\.(?= (?:but|instead|especially|and|then|which|however)\b)")
    ABBREVIATIONS = {"etc", "approx", "vol", "misc", "dept", "incl", "est", "esp", "feat", "min", "max", "sec"}

    def fix(self, m, para):
        words = re.findall(r"[^\W\d_]+", before(m.string, m.start()))
        if (words and words[-1] in self.ABBREVIATIONS) or in_url(m.string, m.start()):
            return None
        return ",", "period before a lowercase joining word"


@register
class BrokenParagraph(Checker):
    """A paragraph that ends mid-sentence and continues in the next one."""

    id, section, title, default_selected = "split_para", OCR, "Paragraph split mid-sentence", False
    FRAGMENT = re.compile(r"[^\W\d_][^\s.!?:]*(?:\s+\S+){0,3}?[.!?:…][\"”’'.!?…]*")

    def check(self, para):
        doc, nxt_i = para.doc, para.index + 1
        t = para.text.rstrip()
        if len(t) < 30 or not (t[-1].islower() or t[-1] == ",") or nxt_i >= len(doc.paragraphs):
            return  # cheap text test first; the tree checks are slower
        nxt = doc.paragraphs[nxt_i]
        n = nxt.text.lstrip()
        if not n[:1].islower() or nxt.block is not para.block.getnext():
            return
        if (
            local(para.block.tag) != "p"
            or local(nxt.block.tag) != "p"
            or join_target(para.block) != nxt.block  # loose text between or after: apply refuses
            or special_context(para.block)
            or special_context(nxt.block)
        ):
            return
        if (para.block.get("class") or "") != (nxt.block.get("class") or ""):
            return  # different styling = probably intentional
        # 'as much as he' + 'could.': a few words that end the sentence can't stand alone
        before = doc.paragraphs[para.index - 1].text.rstrip() if para.index else ""
        tail = (
            t[-1].isalpha()
            and self.FRAGMENT.fullmatch(n.rstrip()) is not None
            and not (before[-1:].isalpha() or before.endswith(","))  # verse: line after line runs on
        )
        yield Finding(
            len(para.text),
            len(para.text),
            None,
            "next paragraph is the end of the sentence" if tail else "next paragraph continues the sentence",
            f"Merge with next: “{n[:40]}…”",
            op=Op.MERGE_NEXT,
            default=tail,
        )


# Words the site dropped (often terms in <angle brackets>, read as HTML tags): 'the , , , and',
# 'one of the  that', 'logged off the .'. Sift can't restore them; it shows where to look.
EMPTY_LIST_RX = re.compile(r"(?<=\w)(?: ,){2,}")
LOST_AFTER = r"(?:the|a|an|of|to|my|his|her|their|our|your|its|this|these|those|in|on|with|from|by|called|named)"
GAP_RX = re.compile(r"(?i)(?<![\w'’])" + LOST_AFTER + r"(  +)(?=[a-z])")
BEFORE_STOP_RX = re.compile(r"(?i)(?<![\w'’])(?:the|a|an|my|his|her|their|our|your|its)( +)(?=[,.!?;:](?:\s|$))")


@register
class LostText(Checker):
    """Gaps where the website dropped words. A note, never a fix: compare with another copy."""

    id, section, title, languages = "lost_text", OCR, "Words missing (dropped by the website)", {"en"}
    default_selected = False
    KEY = "words missing here: sites drop terms written like <this>"

    def prepare(self, book, cfg):
        size = doubles = 0
        for p in book.paragraphs():
            size += len(p.text)
            doubles += p.text.count("  ")
        self.gaps = doubles < 20 or doubles * 12_000 < size  # few, or under 1 per ~2000 words: not typewriter

    def check(self, para):
        t = para.text
        if ", ," in t:
            for m in EMPTY_LIST_RX.finditer(t):
                yield self._note(para, m.start(), m.end(), "a list with its words missing")
        if self.gaps and "  " in t:
            for m in GAP_RX.finditer(t):
                yield self._note(para, m.start(1), m.end(1), f"nothing after “{m.group(0).strip()}”")
        for m in BEFORE_STOP_RX.finditer(t) if any(f" {c}" in t for c in ",.!?;:") else ():
            if not para.touches_virtual(m.start(1), m.end(1) + 1) and t[m.end(1) : m.end(1) + 3] != ", ,":
                yield self._note(para, m.start(1), m.end(1), f"nothing after “{m.group(0).strip()}”")

    def _note(self, para: Paragraph, s: int, e: int, what: str) -> Finding:
        around = squash(para.text[max(0, s - 40) : e + 30])
        return Finding(s, e, None, self.KEY, f"{what}: “…{around}…”. Compare with the source", op=Op.NOTE)
