"""Site watermarks that scrapers inject into chapters (e.g. 'Read more at NovelFull')."""

from __future__ import annotations

import re
from typing import Iterator

from sift.checkers.base import INJECT, Checker, register
from sift.clean.issues import Finding, Op
from sift.common.textutil import EM_DASH, EN_DASH, detection_view, script_of
from sift.epub.xmlutil import removable

_W = r"[\s_.,~|·-]*"


def _sp(word: str) -> str:
    """'panda' -> 'p\\s?a\\s?n\\s?d\\s?a': the name also when spelled out 'p a n d a'."""
    return r"\s?".join(word)


WATERMARK_RX = re.compile(
    r"(?i)(?<!\w)(?P<lead>(?:[/|\\"
    + EN_DASH
    + EM_DASH
    + r"]\s*)?(?:(?:read|find)\s+(?:more\s+|the\s+(?:latest|next)\s+|new\s+)?"
    r"(?:chapters?\s+|novels?\s+|comics?\s+)?(?:on|at|in)\s+(?:our\s+)?"
    # 'Want to see more chapters? Please visit', 'Update faster, please come to'
    r"|(?:(?:(?:do\s+you\s+)?want\s+to\s+(?:see|read)|(?:to\s+)?read)\s+more(?:\s+chapters?)?|update\s+faster"
    r"|for\s+(?:more|the\s+latest)(?:\s+chapters?)?)[\s?,.!]*(?:please\s+)?(?:visit|come\s+to|go\s+to)\s+(?:www\.)?"
    r"|you(?:'|’)?re\s+reading\s+(?:this\s+)?(?:on|at)\s+(?:our\s+)?"
    r"|(?P<weak>(?:please\s+)?(?:visit|go\s+to|come\s+to)\s+(?:on\s+|at\s+)?(?:our\s+)?(?:www\.)?)"
    r"|(?:this\s+chapter\s+is\s+)?(?:update[sd]?|upload(?:ed)?)\s+(?:by|on|at)\s+)?)"
    r"(?P<site>" + _sp("light") + _W + _sp("novel") + r"(?:" + _W + r"(?:cave|world|pub|bastion|reader))?"
    r"|" + _sp("novel") + _W + r"(?:cave|world|bin|full|fire|hall|updates|bird|next)"
    r"|" + _sp("free") + _W + _sp("web") + _W + _sp("novel") + r"|web" + _W + r"novel|wuxia" + _W + r"world"
    r"|box" + _W + r"novel|" + _sp("panda") + _W + _sp("novel") + r"|read" + _W + r"novel" + _W + r"full"
    r"|[^\W_]+novel[^\W_]*|novel[^\W_]+)(?![^\W\d_])"
    r"(?P<dom>" + _W + r"(?:c" + _W + r"[o0]" + _W + r"m|net|org|live|xyz|cc|io|me)(?!\w))?"
    r"(?:\s*should\s+not\s+be\s+ignored)?(?:[\s.,!]*(?:thanks?|tks|thx)(?:\s+you)?\s*!*)?[\s.…~]*"
)


_WATERMARK_HINT = re.compile(r"(?i)n\s?o\s?v\s?e\s?l|wuxia")
GENERIC = {"lightnovel", "webnovel"}  # also plain words ('a web novel'): need a .com or a disguise
# English words, never a site: 'nobles you would find in novels'
WORDS = {"novels", "novella", "novellas", "novelist", "novelists", "novelistic", "novelty", "novelties"}
WORDS |= {"novelize", "novelized", "novelise", "novelised", "novelization", "novelisation"}


KNOWN_SITE_RX = re.compile(
    r"lightnovel(?:cave|world|pub|bastion|reader)?|novel(?:cave|world|bin|full|fire|hall|"
    r"updates|bird|next)|freewebnovel|webnovel|wuxiaworld|boxnovel|pandanovel|readnovelfull"
)


TITLED_RX = re.compile(r"[A-Z][a-z]+(?:\s[A-Z][a-z]+)+")


_EXOTIC_PREFILTER = re.compile("[԰-᳿Ⰰ-ⷿꀀ-꯿]")


_COMMON_SCRIPTS = {"LATIN", "CYRILLIC", "GREEK", "COMBINING", "MODIFIER"}


@register
class InjectedWatermark(Checker):
    """Site watermarks that scrapers inject between sentences ('lіghtnоvеlcave․c~оm.')."""

    id, section, title, priority = "watermark", INJECT, "Injected site watermark", 30
    meta_ok = True

    def check(self, para):
        t = para.text
        view, idx = detection_view(t)
        if not _WATERMARK_HINT.search(view):
            yield from self._exotic(t, [])
            return
        cuts: list[tuple[int, int]] = []
        for m in WATERMARK_RX.finditer(view):
            s = idx[m.start()] if idx else m.start()
            e = idx[m.end()] if idx else m.end()
            while para.virtual and e > s and t[e - 1].isspace() and para.touches_virtual(s, e):
                e -= 1  # trailing space ran into a block break: scan.py would drop the whole cut
            site = re.sub(r"[\W_]", "", m.group("site")).lower()
            disguised = re.sub(r"\s", "", t[s:e]) != re.sub(r"\s", "", view[m.start() : m.end()])
            lead = bool(re.search(r"[a-z]", m.group("lead") or "", re.I))
            token_start = max(t.rfind(c, 0, s + 1) for c in " \u00a0\t\n") + 1
            if not lead and re.search(r"://|www\.", t[token_start:e], re.I):
                continue  # part of a real URL: 'https://novelfull.com/...'
            compact = re.fullmatch(r"[^\W\d_]+", m.group("site")) is not None
            # 'Panda Novel' in a sentence; in a title every word is capitalised anyway
            titled = not para.meta and TITLED_RX.fullmatch(m.group("site")) is not None
            if site in WORDS and not m.group("dom"):
                continue
            if not KNOWN_SITE_RX.fullmatch(site):
                if not ((lead and not m.group("weak")) or m.group("dom")):
                    continue  # unknown '…novel…' word: only after 'Read more at' / with .com ('come to novels')
            elif not (m.group("dom") or disguised or ((compact or lead or titled) and site not in GENERIC)):
                continue  # plain prose: 'a web novel', 'light novel readers', 'a panda novel'
            j, k = s - 1, e  # '( NovelFull )', '[ Updated by NovelFull.Com ]'
            while j >= 0 and t[j] in " \u00a0\t":
                j -= 1
            while k < len(t) and t[k] in " \u00a0\t":
                k += 1
            if j >= 0 and k < len(t) and t[j] + t[k] in ("()", "[]", "【】", "<>", "（）"):
                s, e = j, k + 1
                while e < len(t) and t[e] in " \u00a0\t":
                    e += 1
            if not t[e:].strip():  # at paragraph end: drop the space before it
                while s > 0 and t[s - 1] in " \u00a0\t":
                    s -= 1
                if s >= 2 and t[s - 2 : s] == ".?" and (s == 2 or t[s - 3] != "."):  # 'asked.? Panda Novel'
                    s -= 1  # a stray '?' glued on with it; 'Wait...?' keeps its question mark
            dom = re.sub(r"[\W_]", "", m.group("dom") or "").lower().replace("0", "o")
            key = site + (f".{dom}" if dom else "") + (" (disguised with lookalike characters)" if disguised else "")
            cuts.append((s, e))
            if not t[:s].strip() and not t[e:].strip() and removable(para.block):
                yield Finding(
                    0, len(t), None, key, f"Paragraph is only injected text “{t.strip()}”", op=Op.REMOVE_BLOCK
                )
            else:  # a block that can't go (an id, nested paragraphs) still loses the text
                yield Finding(s, e, "", key, f"Remove injected text “{t[s:e].strip()}”")
        yield from self._exotic(t, cuts)

    @staticmethod
    def _exotic(t: str, cuts: list[tuple[int, int]]) -> Iterator[Finding]:
        """Runs of words mixing Latin with letters from unrelated scripts ('ᰍaꪧda ᱅o᱇ꫀl')."""
        if not _EXOTIC_PREFILTER.search(t):
            return
        run: list[re.Match] = []
        mixed = False

        def flush() -> Iterator[Finding]:
            if run and mixed:
                s, e = run[0].start(), run[-1].end()
                while e < len(t) and t[e] in " \u00a0":
                    e += 1
                if any(a < e and s < b for a, b in cuts):
                    return  # a watermark cut above already takes it
                yield Finding(
                    s,
                    e,
                    "",
                    "text spelled with letters from unusual scripts",
                    f"Remove “{t[s:e].strip()}” (lookalike letters, typically a site name)",
                )

        for m in re.finditer(r"\S+", t):
            scripts = {script_of(c) for c in m.group() if c.isalpha()}
            odd = scripts - _COMMON_SCRIPTS
            if odd:
                run.append(m)
                mixed |= "LATIN" in scripts
                continue
            yield from flush()
            run, mixed = [], False
        yield from flush()
