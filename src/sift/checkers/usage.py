"""Words used for one another, judged by the words around them."""

from __future__ import annotations

import re
from typing import Optional

from sift.checkers.base import GRAMMAR, RegexChecker, register
from sift.common.textutil import DASHES
from sift.epub.book import Paragraph

# What may follow the phrase when it leaves no room for an object.
BOUNDARY = (
    rf"(?=\s*(?:$|[.,;:!?\u2026)\]{re.escape(DASHES)}-])|[\"\u201d\u2019]"
    r"|\s+(?:and|or|but|nor|so|yet|as|when|while|where|because|since|until|though|although|if|with|without"
    r"|in|on|at|of|for|from|by|to|near|beside|under|over|behind|beneath|amid|among|before|after|like)\b)"
)
GROUND = re.compile(rf"\s+on\s+the\s+(?:ground|floor){BOUNDARY}")
# Ticked only after "to be" or "remain".
RESTING = re.compile(
    r"\s+(?:there|motionless|dead|unconscious|flat|on\s+the\s+bed|on\s+(?:his|her|its|their|my|your)\s+(?:back|side)"
    rf"|in\s+(?:ambush|wait|bed|a\s+pool)){BOUNDARY}"
)

# Senses where something is being put down, so "laying" is right.
PLACING = re.compile(
    r"\s+(?:on\s+hands\b|on\s+the\s+(?:charm|guilt)\b|on\s+(?:a|another|the)\s+(?:coat|layer)\b"
    r"|in\s+(?:the\s+)?(?:supplies|stores|provisions)\b)"
)
BE_BEFORE = re.compile(
    r"(?:\b(?:am|is|are|was|were|be|been|being|isn['’]t|aren['’]t|wasn['’]t|weren['’]t|remain(?:s|ed)?)|['’](?:m|re|s))"
    r"\s+(?:(?:still|just|now|simply)\s+){0,2}$",
    re.IGNORECASE,
)
LAYERS = re.compile(r"\b(?:eggs?|hens?|birds?|chickens?|goose|geese|turtles?)\b", re.IGNORECASE)


@register
class LayLie(RegexChecker):
    id, section, title = "lay_lie", GRAMMAR, "Laying for lying"
    languages = {"en"}
    # The lookbehind sits after the first letter so the regex engine can still search for "aying"
    rx = re.compile(r"[Ll](?<![\w-].)aying(?=\s+(?:on|in|there|motionless|dead|unconscious|flat)(?![\w-]))")

    def fix(self, m: re.Match, para: Paragraph) -> Optional[tuple]:
        text = m.string
        if PLACING.match(text, m.end()):
            return None
        sure = GROUND.match(text, m.end()) or (
            RESTING.match(text, m.end()) and BE_BEFORE.search(text, max(0, m.start() - 40), m.start())
        )
        word = "Lying" if m.group(0)[0] == "L" else "lying"
        return word, "laying → lying", bool(sure) and not LAYERS.search(text)
