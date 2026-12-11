"""Website leftovers: footers, 'COMMENT' buttons and translator credit lines."""

from __future__ import annotations

import re
from collections import Counter, defaultdict

from sift.checkers.base import INJECT, Checker, register
from sift.clean.issues import Finding, Op
from sift.common.textutil import squash
from sift.epub.xmlutil import local, removable

# (pattern, group key, lowercase word it always contains: a cheap test before the regex runs)
SITE_JUNK = [
    (
        re.compile(r"if you find any errors\s*\(\s*broken links.*?as soon as possible\.?", re.I | re.S),
        "site footer: “If you find any errors … report chapter …”",
        "broken links",
    ),
    (
        re.compile(r"find authori[sz]ed novels in webnovel.*?(?:for visiting|webnovel\.com)\s*[.。]?", re.I | re.S),
        "site ad: “Find authorized novels in Webnovel …”",
        "webnovel",
    ),
    (
        re.compile(r"please (?:go to|visit) \S+\s+to read the latest chapters?(?: for free)?\.?", re.I),
        "site ad: “visit … to read the latest chapters”",
        "latest chapter",
    ),
    (  # 'update faster perks? google search pan.da no.vel, remember to remove punctuation'
        re.compile(
            r"(?:update\s+faster(?:\s+perks)?\s*[?!.,]*\s*)?(?:google\s+)?search\s+[\w.\s-]{1,30}?,?\s*"
            r"remember\s+to\s+remove\s+(?:the\s+)?punctuation\s*[.!]?\s*",
            re.I,
        ),
        "site ad: “search … remember to remove punctuation”",
        "punctuation",
    ),
]


# WebToEpub's information page: 'Table of Contents URL: https://…'. A bare address is only listed.
SOURCE_LINK_RX = re.compile(
    r"(?i)^\W*(?:(?P<label>table\s+of\s+contents\s+url|source(?:\s+url)?|original\s+url|chapter\s+url)\s*[:：]\s*)?"
    r"(?:https?://|www\.)\S+$"
)


# 'Discord link : /XkXXbahPHf', 'Patreon: patreon.com/x': a label and one link, nothing else.
PROMO_LINK_RX = re.compile(
    r"(?i)^\W*(?:join\s+(?:us\s+on\s+|our\s+|my\s+|the\s+)?)?(?:discord|patreon|ko-?fi|paypal)"
    r"(?:\s+(?:link|server|invite|page))?\s*[:：]\s*\S+$"
)


# '(T/N: Oppa means older brother)', '[TL Note: …]', or a line 'TLN: …' of its own
NOTE_LABEL = r"(?:t/n|tn|tln|tl\s?note|translator'?s?\s+note)\s*(?:[:：]|[.\-](?=\s))\s*"  # 'TN-42' is a name
INLINE_NOTE_RX = re.compile(
    r"(?i)(?P<lead>\s*)[(\[]\s*" + NOTE_LABEL + r"(?P<body>(?:[^()\[\]]|\([^()]*\)){1,600}?)\s*[)\]](?P<trail>\s*)"
)
LINE_NOTE_RX = re.compile(r"(?i)^\s*[(\[]?\s*" + NOTE_LABEL + r"(?P<body>.+?)\s*[)\]]?\s*$")


def note_body(text: str) -> str:
    """The words of a translator's note, without its brackets and 'T/N:' label."""
    m = INLINE_NOTE_RX.fullmatch(text) or LINE_NOTE_RX.match(text)
    return squash(m.group("body")) if m else squash(text)


NAV_JUNK_RX = re.compile(
    r"(?i)^[-=*~_.:|<>()\[\]\s\u2013\u2014]*(?:comments?|report chapter|next chapter|previous chapter|"
    r"prev chapter|chapter list|advertisements?|sponsored content|add to library|bookmark|read more)"
    r"[-=*~_.:|<>()\[\]\s\u2013\u2014]*$"
)  # '---Read More---' too, but not a line of dialogue ('"Comments?"')


CREDIT_LABEL = (
    r"(?:translator|translated by|editor|edited by|proofreader|proofread by|tl|tlc|ed|pr|qc|"
    r"raw provider)s?"
)


# A credited name: 1-4 words, no sentence punctuation.
CREDIT_NAME = r"[^\s:：|/&;.!?“”\"]+(?:\s[^\s:：|/&;.!?“”\"]+){0,3}"


CREDIT_LINE_RX = re.compile(r"(?i)^\W*(?:" + CREDIT_LABEL + r"\s*[:：]\s*" + CREDIT_NAME + r"\s*(?:[|/,&;]\s*)?)+\W*$")


CREDIT_NAME_RX = re.compile(
    r"(?i)" + CREDIT_LABEL + r"\s*[:：]\s*(" + CREDIT_NAME + r")\s*(?=$|[|/&;]|" + CREDIT_LABEL + r"\s*[:：])"
)


_squash = squash  # short local name, used a lot below


_DIGITS_RX = re.compile(r"\d+")


def _shape(text: str) -> str:
    """'Chapter 12 by X' and 'Chapter 13 by X' look the same: digits become '#'."""
    return _DIGITS_RX.sub("#", text.lower())


@register
class SiteBoilerplate(Checker):
    """Website leftovers: footers, 'COMMENT' buttons, credit lines, repeated junk."""

    id, section, title, priority = "boilerplate", INJECT, "Site boilerplate & credits", 40

    def prepare(self, book, cfg):
        chapters = [d for d in book.docs if d.in_spine]
        seen: dict[str, set[str]] = defaultdict(set)
        names: Counter[str] = Counter()
        for d in chapters:
            for p in d.paragraphs:
                t = p.squashed
                if CREDIT_LINE_RX.match(t) and len(t) <= 160:
                    names.update(n.strip() for n in CREDIT_NAME_RX.findall(t) if n.strip())
                elif len(t) >= 40 and local(p.block.tag) not in {"h1", "h2", "h3", "h4", "h5", "h6"}:
                    seen[_shape(t)].add(d.href)
        floor = max(5, len(chapters) // 4)
        self.repeated = {k: len(v) for k, v in seen.items() if len(v) >= floor}
        self.total = max(len(chapters), 1)
        known = sorted((re.escape(n) for n in names if len(n) <= 40), key=len, reverse=True)
        self.inline_credit = (
            re.compile(
                r"(?i)^\W*(?:" + CREDIT_LABEL + r"\s*[:：]\s*(?:" + "|".join(known) + r")\s*(?:[|/,&;]\s*)?)+\s*"
            )
            if known
            else None
        )

    def _whole(self, para, key, msg, default=True):
        """Finding that removes the whole paragraph, or its text when the block must stay (an id)."""
        if removable(para.block):
            return Finding(0, len(para.text), None, key, msg, op=Op.REMOVE_BLOCK, default=default)
        t = para.text
        s, e = len(t) - len(t.lstrip()), len(t.rstrip())
        if para.touches_virtual(s, e):  # text around nested blocks: only a person can untangle it
            return Finding(0, len(t), None, key, msg, op=Op.NOTE, default=default)
        return Finding(s, e, "", key, msg, default=default)

    def check(self, para):
        if para.meta:
            return
        t = para.squashed
        if not t:
            return
        text = para.text
        low = text.lower()
        for rx, key, hint in SITE_JUNK:
            hits = list(rx.finditer(text)) if hint in low else None
            if hits:
                if not _squash(rx.sub("", text)):
                    yield self._whole(para, key, "Remove this site footer/ad")
                    return
                for m in hits:
                    s, e = m.start(), m.end()
                    if not text[e:].strip():  # at paragraph end: drop the space before it
                        s = len(text[:s].rstrip(" \u00a0\t"))
                    yield Finding(s, e, "", key, "Remove this site footer/ad")
                return
        m = SOURCE_LINK_RX.match(t)
        if m:
            labelled = bool(m.group("label"))
            key = "link to the site the book was saved from" if labelled else "paragraph that is only a web address"
            yield self._whole(para, key, f"“{t}”", default=labelled)
            return
        if PROMO_LINK_RX.match(t):
            yield self._whole(para, "community or donation link (Discord, Patreon…)", f"“{t}”")
            return
        if NAV_JUNK_RX.match(t):
            yield self._whole(para, f"site button text: “{t}”", "Leftover website button/label")
            return
        if CREDIT_LINE_RX.match(t) and len(t) <= 160:
            yield self._whole(para, "translator/editor credit line", f"“{t}”", default=False)
            return
        if self.inline_credit:
            m = self.inline_credit.match(para.text)
            if m and m.end() < len(para.text):
                yield Finding(
                    m.start(),
                    m.end(),
                    "",
                    "translator/editor credit before the text",
                    f"Remove “{_squash(m.group())}”",
                    default=False,
                )
                return
        n = self.repeated.get(_shape(t)) if self.repeated else None
        if n:
            yield self._whole(
                para,
                f"identical paragraph in {n / self.total:.0%} of chapters (likely boilerplate)",
                f"“{t[:80]}” repeats in {n} chapters",
                default=False,
            )


AD_SIGNALS = [
    re.compile(r"(?i)download(?:ing)?\s+(?:our|the)\s+(?:mobile\s+)?app"),
    re.compile(r"(?i)download\s+all\s+your\s+favou?rite\s+(?:light\s+)?novels"),
    re.compile(r"(?i)stay\s+up\s+to\s+date\s+on\s+(?:light\s+)?novels"),
    re.compile(r"(?i)\bj-?novels(?:\.\w+)?\b"),
    re.compile(r"(?i)\bzerobooks\b"),
]


@register
class AdPage(Checker):
    """A short page that only advertises the site or app the book came from (JNovels, Zerobooks)."""

    id, section, title = "ad_page", INJECT, "Distributor ad page"
    MAX_WORDS = 150  # a real chapter is longer; ad pages are a few lines

    def prepare(self, book, cfg):
        self.ads: dict[str, int] = {}
        for d in book.docs:
            if not d.in_spine:
                continue
            body = " ".join(p.text for p in d.paragraphs if not p.meta)
            if len(body.split()) > self.MAX_WORDS:
                continue
            hits = sum(1 for rx in AD_SIGNALS if rx.search(body))
            if hits >= 2:
                self.ads[d.href] = hits

    def check(self, para):
        if para.meta or para.doc.href not in self.ads:
            return
        if next(p for p in para.doc.paragraphs if not p.meta) is para:
            msg = f"{para.doc.label} only advertises an app or site; removing it also removes it from the contents"
            yield Finding(0, len(para.text), None, "advertises an app or site, nothing else", msg, op=Op.REMOVE_DOC)


@register
class TranslatorNote(Checker):
    """'(T/N: …)' inside the story: moved to a footnote at the chapter end, or (if picked) removed."""

    id, section, title, priority = "translator_note", INJECT, "Translator's note", 35
    MOVE, CUT = "translator's note → footnote at the end of the chapter", "translator's note: remove it"

    def check(self, para):
        t = para.text
        low = t.lower()
        if not ("n:" in low or "note" in low or "n -" in low or "n." in low) or para.block.getparent() is None:
            return
        if local(para.block.getparent().tag) == "aside" or para.block.get("id", "").startswith("sift-tn"):
            return  # our own footnote
        line = LINE_NOTE_RX.match(t)
        if line and not para.virtual:
            body = squash(line.group("body"))
            yield Finding(0, len(t), "", self.MOVE, f"“{body}” becomes a footnote", op=Op.FOOTNOTE)
            op = Op.REMOVE_BLOCK if removable(para.block) else Op.REPLACE
            yield Finding(0, len(t), None if op == Op.REMOVE_BLOCK else "", self.CUT, f"“{body}”", op=op, default=False)
            return
        for m in INLINE_NOTE_RX.finditer(t):
            s = m.start()  # 'word (T/N: …) next' -> 'word next'; at the start the space after goes
            e = m.end() - len(m.group("trail")) if m.group("lead") else m.end()
            if para.touches_virtual(s, e):
                continue
            body = squash(m.group("body"))
            yield Finding(s, e, "", self.MOVE, f"“{body}” becomes a footnote", op=Op.FOOTNOTE)
            yield Finding(s, e, "", self.CUT, f"“{body}”", default=False)
