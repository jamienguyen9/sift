"""Website leftovers: footers, 'COMMENT' buttons and translator credit lines."""

from __future__ import annotations

import re
from collections import Counter, defaultdict

from sift.checkers.base import INJECT, Checker, register
from sift.clean.issues import Finding, Op
from sift.clean.notes import INLINE_NOTE_RX, LINE_NOTE_RX
from sift.common.textutil import squash
from sift.epub.xmlutil import local, removable

# 'meownovel.com' with spaces between the letters
_MEOW = r"m\s?e\s?o\s?w\s?n\s?o\s?v\s?e\s?l\s*\.\s*c\s?o\s?m"


_FREE = r"(?:t/n note:\s*)?to get more free chapters quickly support us on"


# (pattern, group key, lowercase text it always contains, or a tuple of alternatives: a cheap test first)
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
    (  # only alone, bracketed or ending a paragraph: the same words in quotes are dialogue
        re.compile(
            r"\[\s*do you want to read more chapters\s*\?\s*\]"
            r"|(?:(?:^|(?<=\n))[ \u00a0\t]*|(?<=[.!?…\"”'’\]])[ \u00a0\t]+)"  # a line start: '<br>' too
            r"do you want to read more chapters\s*\?(?=\s*$)",
            re.I,
        ),
        "site ad: “Do you want to read more chapters?”",
        "read more chapters",
    ),
    (
        re.compile(
            rf"(?:read first at|latest update on|read only at) {_MEOW}\.?"
            rf"|{_MEOW} is releasing your favorite novel\.?"
            rf"|you can read this novel at {_MEOW} for better experience\.?"
            rf"|{_MEOW} will be your favorite novel site\.?",
            re.I,
        ),
        "site ad: “… meownovel.com …”",
        (  # the lead-ins: the name can be spaced out in too many ways
            "read first at",
            "latest update on",
            "read only at",
            "is releasing your favorite novel",
            "you can read this novel at",
            "will be your favorite novel site",
        ),
    ),
    (
        re.compile(r"please read this chapter at (?:www\.)?lightnovelreader\.com for faster releases\.?", re.I),
        "site ad: “read this chapter at lightnovelreader.com …”",
        "faster releases",
    ),
    (
        re.compile(
            r"(?:(?<!\S)[”\"]\s*)?search\s+freewebnovel\s*\.\s*com\.?\s+on\s+google(?:[”\"]\.?|\.)?",
            re.I,
        ),
        "site ad: “Search Freewebnovel.com on google”",
        "freewebnovel",
    ),
    (
        re.compile(r"you can read the novel online free at latestnovel\.net or novelzone\.net\.?", re.I),
        "site ad: “read the novel online free at …”",
        "novelzone",
    ),
    (
        re.compile(r"this chapter upload first at novelnext\.com\.?", re.I),
        "site ad: “This chapter upload first at NovelNext.com”",
        "upload first",
    ),
    (
        re.compile(r"thank you for reading this story at novelsemperor\.com\.?", re.I),
        "site ad: “Thank you for reading this story at novelsemperor.com”",
        "novelsemperor",
    ),
    (
        re.compile(r"visit our comic site webnovel\.live\.?", re.I),
        "site ad: “Visit our comic site Webnovel.live”",
        "webnovel.live",
    ),
    (
        re.compile(
            r"(?:(?<!\*)\*+\s*)?can[’']t wait until tomorrow to see more\?\s*(?:want to show your support\?\s*)?"
            r"to read premium additional chapters ahead of time!?"
            r"|(?:^|(?<=\n))[ \u00a0\t]*to read premium additional chapters ahead of time!?(?=\s*$)",  # alone
            re.I,
        ),
        "site ad: “Can't wait until tomorrow to see more? …”",
        "premium additional chapters",
    ),
    (  # free text after 'support us on' only inside brackets: otherwise it is the story
        re.compile(
            rf"\[\s*{_FREE}[^\[\]]{{0,80}}\]"
            rf"|(?:\[\s*)?{_FREE}(?:\s+patreon(?![\w/]|\.\w)[.!]?|(?=\s*$))",
            re.I,
        ),
        "site ad: “To get more free chapters quickly support us on …”",
        "free chapters quickly",
    ),
    (
        re.compile(  # after 'contact us on' take only an address, never the words that follow
            r"for more and better novels? updates\b[.!]?\s*(?:please\s+)?"
            r"(?:if you have any suggestions, please give it on the comment box or\s+)?contact us on\b"
            r"(?:\s+(?:https?://\S+|discord(?:\.gg|\.com)?\b(?:/[\w-]+)*"
            r"|(?:[\w-]+\.)+(?:com|net|org|gg)\b(?:/[\w-]+)*))?[.!]?",
            re.I,
        ),
        "site ad: “For more and better novels updates …”",
        "better novel",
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


_GAP = " \u00a0\t"


def _unwrap(text: str, virtual: frozenset[int]) -> str:
    """Source line wraps as spaces (same offsets): only a '<br>' or block starts a line."""
    if "\n" not in text and "\r" not in text:
        return text
    return "".join(" " if c in "\r\n" and i not in virtual else c for i, c in enumerate(text))


def _site_hits(text: str) -> tuple[list[tuple[int, int, str]], str]:
    """Every SITE_JUNK match as (start, end, key), and the text with them blanked out."""
    hits: list[tuple[int, int, str]] = []
    work = text
    while True:  # again after blanking: one ad can hide that another ends the paragraph
        low = work.lower()
        new = [
            (*m.span(), key)
            for rx, key, hint in SITE_JUNK
            if (hint in low if isinstance(hint, str) else any(h in low for h in hint))
            for m in rx.finditer(work)
        ]
        if not new:
            break
        for s, e, key in new:
            work = work[:s] + " " * (e - s) + work[e:]
        hits += new
    merged: list[tuple[int, int, str]] = []
    for s, e, key in sorted(hits):  # overlapping or neighbouring ads become one cut
        if merged and not text[merged[-1][1] : s].strip(_GAP):
            first, end, key = merged.pop()
            s, e = first, max(end, e)
        merged.append((s, e, key))
    return merged, work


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
        view = _unwrap(para.text, para.virtual)
        hits, rest = _site_hits(view)
        if hits:
            if not _squash(rest):
                yield self._whole(para, hits[0][2], "Remove this site footer/ad")
                return
            for start, end, key in hits:
                # leave no leading, double or trailing space
                if not view[end:].strip() or not view[:start].strip() or view[start - 1] in _GAP:
                    while end < len(view) and view[end] in _GAP:
                        end += 1
                if not view[end:].strip():  # at paragraph end: the space before goes too (a <br> stays)
                    while start and view[start - 1] in _GAP:
                        start -= 1
                yield Finding(start, end, "", key, "Remove this site footer/ad")
            return
        link = SOURCE_LINK_RX.match(t)
        if link:
            labelled = bool(link.group("label"))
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
            credit = self.inline_credit.match(para.text)
            if credit and credit.end() < len(para.text):
                yield Finding(
                    credit.start(),
                    credit.end(),
                    "",
                    "translator/editor credit before the text",
                    f"Remove “{_squash(credit.group())}”",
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
