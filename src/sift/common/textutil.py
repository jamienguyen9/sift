"""Small text helpers: language tags, edit distance, lookalike letters, dash constants."""

from __future__ import annotations

import re
import unicodedata
from typing import Optional

from sift.common.constants import V_BREAK, V_OBJECT


def plural(n: int, word: str, many: str = "") -> str:
    """'1 fix', '12 fixes': n and the word in the right form (many defaults to word + 's')."""
    return f"{n:,} {word if n == 1 else many or word + 's'}"


def normalize_lang(tag: str) -> str:
    """'en_US' / 'EN-us' / ' en ' -> 'en-US' / 'en'; '' if unusable."""
    parts = [p for p in re.split(r"[-_\s]+", tag.strip()) if p]
    if not parts or not parts[0].isalpha():
        return ""
    return "-".join([parts[0].lower()] + [p.upper() if len(p) == 2 else p for p in parts[1:]])


def fold(s: str) -> str:
    """Strip diacritics: 'naïve' -> 'naive'."""
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


def osa(a: str, b: str) -> int:
    """How many one-letter edits turn a into b: add, remove, change, or swap two neighbours."""
    if a == b:
        return 0
    d = [[0] * (len(b) + 1) for _ in range(len(a) + 1)]
    for i in range(len(a) + 1):
        d[i][0] = i
    for j in range(len(b) + 1):
        d[0][j] = j
    for i in range(1, len(a) + 1):
        for j in range(1, len(b) + 1):
            d[i][j] = min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + (a[i - 1] != b[j - 1]))
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                d[i][j] = min(d[i][j], d[i - 2][j - 2] + 1)
    return d[-1][-1]


WORD_RX = re.compile("[^\\W\\d_](?:[^\\W\\d_]|[\u00ad\u034f\u200b-\u200d\u2060\ufeff]|['’ʼ](?=[^\\W\\d_]))*")


INVISIBLE_CHARS = "\u00ad\u034f\u200b-\u200d\u2060\ufeff"


INVISIBLE_RX = re.compile("[" + INVISIBLE_CHARS + "]")


_INVISIBLE_SET = {"\u00ad", "\u034f", "\u200b", "\u200c", "\u200d", "\u2060", "\ufeff"}


CONFUSABLES = str.maketrans(
    {
        "а": "a",
        "е": "e",
        "о": "o",
        "р": "p",
        "с": "c",
        "у": "y",
        "х": "x",
        "і": "i",
        "ј": "j",
        "ѕ": "s",
        "ԁ": "d",
        "ԛ": "q",
        "ԝ": "w",
        "һ": "h",
        "ӏ": "l",
        "ɡ": "g",
        "ν": "v",
        "ο": "o",
        "ρ": "p",
        "А": "A",
        "В": "B",
        "Е": "E",
        "К": "K",
        "М": "M",
        "Н": "H",
        "О": "O",
        "Р": "P",
        "С": "C",
        "Т": "T",
        "Х": "X",
        "І": "I",
        "Ј": "J",
        "Ѕ": "S",
        "Ү": "Y",
        "Ԍ": "G",
        "Ԝ": "W",
        "Α": "A",
        "Β": "B",
        "Ε": "E",
        "Ζ": "Z",
        "Η": "H",
        "Ι": "I",
        "Κ": "K",
        "Μ": "M",
        "Ν": "N",
        "Ο": "O",
        "Ρ": "P",
        "Τ": "T",
        "Υ": "Y",
        "Χ": "X",
        "․": ".",
        "‧": ".",
        "．": ".",
    }
)


SUSPICIOUS_RX = re.compile("[" + INVISIBLE_CHARS + "Ͱ-ԯ․‧！-～\U0001d400-\U0001d7ff]")


def script_of(c: str) -> str:
    """Unicode script name of a character, e.g. 'LATIN' or 'CYRILLIC'."""
    return unicodedata.name(c, "").split(" ", 1)[0]


def _pairs(spec: str) -> dict[str, str]:
    """'ƀb ɓb' -> {'ƀ': 'b', 'ɓ': 'b'}."""
    return {p[0]: p[1:] for p in spec.split()}


# Letters that look Latin but don't decompose to it ('ɳ', 'ø', 'σ', '૦'): a site name disguised
# with them ('fгee𝑤ebɳoveɭ.cøm') must still read as the site. Only for finding watermarks.
LOOKALIKES = str.maketrans(
    {chr(k): v for k, v in CONFUSABLES.items()}
    | _pairs(
        "ƀb ɓb ƃb ƈc ȼc ɕc đd ɗd ɖd ƌd ȡd ɇe ǝe ɛe ɘe ƒf ɠg ǥg ħh ɦh ɨi ıi ɩi ɉj ȷj ʝj ƙk łl ƚl ɫl ɬl ɭl ȴl "
        "ɱm ɲn ɳn ƞn ȵn ŋn øo ɵo ƥp ɋq ʠq ɍr ɽr ɾr ɼr ʂs ȿs ƭt ʈt ŧt ʉu ʋv ɏy ƴy ƶz ʐz ʑz ȥz "
        "ØO ŁL ĐD ĦH ƁB ƇC ƑF ƓG ƘK ƝN ƤP ƬT ƲV ƳY ƵZ "
        "ᴀa ʙb ᴄc ᴅd ᴇe ꜰf ɢg ʜh ɪi ᴊj ᴋk ʟl ᴍm ɴn ᴏo ᴘp ʀr ꜱs ᴛt ᴜu ᴠv ᴡw ʏy ᴢz "
        "αa βb γy δd εe ηn ιi κk νv οo ρp σo ςc τt υu χx ωw ϲc ϳj ϵe ϱp "
        "аa бb вb гr еe иu кk мm нh оo пn рp сc тt уy хx шw щw ьb ђh ѓr єe ѕs іi їi јj ћh ќk ўy "
        "ѳo ѵv ѡw ҁc ҏp ґr ғf қk ҝk ңh ҫc үy ұy һh ӏl ӧo ԁd ԛq ԝw "
        "૦o ०o ০o ๐o ๓m օo ոn սu հh ցg"
    )
)


def _plain(ch: str) -> str:
    """ch without accents, as the Latin letter it looks like ('ё' -> 'e', '𝑤' -> 'w', 'ﬁ' -> 'fi')."""
    bare = "".join(c for c in unicodedata.normalize("NFKD", ch) if not unicodedata.combining(c))
    return bare.translate(LOOKALIKES)


_SKELETON_RANGES = [
    (0x00C0, 0x036F),  # Latin-1 letters, Latin Extended, IPA, modifier letters, combining marks
    (0x0370, 0x058F),  # Greek, Cyrillic, Armenian
    (0x1D00, 0x1EFF),  # phonetic extensions, Latin Extended Additional
    (0x2070, 0x218F),  # super- and subscripts, letterlike symbols, Roman numerals
    (0x2460, 0x24FF),  # circled letters
    (0xA700, 0xA7FF),
    (0xFB00, 0xFB06),  # ligatures
    (0xFF01, 0xFF5E),  # fullwidth forms
    (0x1D400, 0x1D7FF),  # mathematical letters
    (0x1F100, 0x1F1FF),  # enclosed letters
]


def _skeleton_table() -> dict[int, str]:
    """Every character _plain changes, and the invisible ones, which go."""
    codes = {cp for a, b in _SKELETON_RANGES for cp in range(a, b + 1)} | set(LOOKALIKES)
    table = {cp: p for cp in codes if (p := _plain(chr(cp))) != chr(cp)}
    return table | {ord(c): "" for c in _INVISIBLE_SET}


def _char_class(codes: set[int]) -> re.Pattern:
    """A regex [...] class of these characters, as ranges. Characters past U+FFFF are matched by their whole
    blocks: re checks those one by one, and 1,000 of them made every search slow."""
    bmp = sorted(c for c in codes if c <= 0xFFFF)
    runs: list[list[int]] = []
    for c in bmp:
        if runs and c == runs[-1][1] + 1:
            runs[-1][1] = c
        else:
            runs.append([c, c])
    body = "".join(re.escape(chr(a)) + (f"-{re.escape(chr(b))}" if b > a else "") for a, b in runs)
    wide = {(a, b) for a, b in _SKELETON_RANGES if a > 0xFFFF and any(a <= c <= b for c in codes)}
    return re.compile("[" + body + "".join(f"{chr(a)}-{chr(b)}" for a, b in sorted(wide)) + "]")


_SKELETON = _skeleton_table()
_DISGUISE_RX = _char_class(set(_SKELETON))
_UNEVEN_RX = _char_class({k for k, v in _SKELETON.items() if len(v) != 1})  # offsets move: they need a map


def detection_view(text: str) -> tuple[str, Optional[list[int]]]:
    """Text with lookalike letters made plain and invisible ones dropped, for finding site names,
    plus a map back to the original offsets (None if nothing moved). Plain text skips all this."""
    if not _DISGUISE_RX.search(text):
        return text, None
    view = text.translate(_SKELETON)
    if not _UNEVEN_RX.search(text):  # one character for one: offsets stay as they are
        return view, None
    idx: list[int] = []
    for i, ch in enumerate(text):
        idx.extend([i] * len(ch.translate(_SKELETON)))
    idx.append(len(text))
    return view, idx


ZERO_WIDTH_RX = re.compile("[\u200b\u200c\u200d\u2060\ufeff\u034f]")


def _emoji(ch: str) -> bool:
    """Part of an emoji: a pictograph or symbol, the emoji style selector, or a skin tone."""
    return ch == "\ufe0f" or ord(ch) >= 0x1F000 or unicodedata.category(ch) == "So"


GLUED = "\u2013\u2014\u2026"  # a word joiner next to these keeps the dash on the line (Standard Ebooks)


def _kept(text: str, k: int) -> bool:
    """A joiner between two emoji, or a word joiner glued to a dash or ellipsis."""
    ch, a, b = text[k], text[k - 1 : k], text[k + 1 : k + 2]
    if ch == "\u200d":
        return bool(a and b) and _emoji(a) and _emoji(b)
    return ch in "\u2060\ufeff" and any(c and c in GLUED for c in (a, b))


def stray_zero_width(text: str) -> list[int]:
    """Positions of zero-width characters that carry nothing. Kept: a joiner between two emoji
    (one picture), and a word joiner next to a dash or ellipsis (no line break there)."""
    return [m.start() for m in ZERO_WIDTH_RX.finditer(text) if not _kept(text, m.start())]


def strip_zero_width(text: str) -> str:
    """text without its stray zero-width characters (see stray_zero_width)."""
    stray = set(stray_zero_width(text))
    return "".join(ch for k, ch in enumerate(text) if k not in stray) if stray else text


def visible_text(text: str) -> tuple[str, Optional[list[int]]]:
    """text without its stray zero-width characters, and where each remaining character sits in
    text (None if there were none). Checks match on this: 'did‌ ‌not not' is a repeat."""
    if not ZERO_WIDTH_RX.search(text):
        return text, None
    stray = set(stray_zero_width(text))
    if not stray:
        return text, None
    keep = [k for k in range(len(text)) if k not in stray]
    return "".join(text[k] for k in keep), keep


def span_back(keep: Optional[list[int]], s: int, e: int, n: int) -> tuple[int, int]:
    """Turn [s, e) in visible_text's output back into offsets in the original text (n = its length)."""
    if keep is None:
        return s, e
    start = keep[s] if s < len(keep) else n
    return start, (keep[e - 1] + 1 if e > s else start)


_SPACES_RX = re.compile(r"\s+")
URL_TAIL_RX = re.compile(r"(?:https?://|www\.)\S*$")
LOOKBACK = 256  # how far back to look for a URL or a word: keeps huge paragraphs fast


def squash(text: str) -> str:
    """Collapse whitespace and drop zero-width characters."""
    return _SPACES_RX.sub(" ", ZERO_WIDTH_RX.sub("", text).replace("\u00a0", " ")).strip()


def before(text: str, i: int) -> str:
    """The LOOKBACK characters before offset i (search these, not all of text[:i])."""
    return text[max(0, i - LOOKBACK) : i]


def in_url(text: str, i: int) -> bool:
    """True if offset i is inside a web address ('www.site.com/x' or 'https://...')."""
    return URL_TAIL_RX.search(before(text, i)) is not None


_LETTERS = "abcdefghijklmnopqrstuvwxyz'"


def edits1(w: str) -> set[str]:
    """All strings one delete / transpose / replace / insert away from w."""
    splits = [(w[:i], w[i:]) for i in range(len(w) + 1)]
    return (
        {a + b[1:] for a, b in splits if b}
        | {a + b[1] + b[0] + b[2:] for a, b in splits if len(b) > 1}
        | {a + c + b[1:] for a, b in splits if b for c in _LETTERS}
        | {a + c + b for a, b in splits for c in _LETTERS}
    )


def _redouble(w: str) -> set[str]:
    out = set()
    for i, c in enumerate(w):
        if i + 1 < len(w) and w[i + 1] == c:
            out.add(w[:i] + w[i + 1 :])  # 'dessicated' -> 'desicated'
        elif i == 0 or w[i - 1] != c:
            out.add(w[: i + 1] + c + w[i + 1 :])  # 'desicated' -> 'desiccated'
    return out


def doublings(w: str) -> set[str]:
    """w with up to two letters doubled or undoubled: the commonest long-word misspelling."""
    first = _redouble(w)
    return first | {y for x in first for y in _redouble(x)}


EM_DASH = "\u2014"
EN_DASH = "\u2013"
DASHES = "-" + EN_DASH + EM_DASH
QUOTE_OPEN = "“‘«„\"'"


LEAD_SKIP = " \t\u00a0" + QUOTE_OPEN + "”’»([{*_" + DASHES


def at_sentence_start(text: str, i: int) -> bool:
    """Is the word starting at i the first word of a sentence/line?"""
    j, saw_open = i - 1, False
    while j >= 0 and text[j] in LEAD_SKIP:
        saw_open |= text[j] in QUOTE_OPEN
        j -= 1
    if j < 0:
        return True
    return text[j] in ".!?…:" + V_BREAK + V_OBJECT or (saw_open and text[j] in ",;")


NOT_XML = re.compile(
    "[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff\ud800-\udfff]"
)  # characters XML can't hold (pasted control codes)
