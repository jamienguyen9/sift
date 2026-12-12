"""Translator's notes ('(T/N: ...)'): found by the boilerplate check, turned into footnotes by apply.py."""

from __future__ import annotations

import re

from sift.common.textutil import squash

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
