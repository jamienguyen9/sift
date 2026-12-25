"""All checkers. Importing a module registers its checkers via @register.
To add a checker module, import it here and list it in __all__."""

from __future__ import annotations

from sift.checkers import (
    apostrophes,
    boilerplate,
    chapters,
    grammar,
    hidden_text,
    ocr,
    package,
    proofread,
    rules,
    spelling,
    typography,
    usage,
    watermarks,
    whitespace,
)
from sift.checkers.base import REGISTRY, SECTION_ORDER, Checker

__all__ = [
    "all_checkers",
    "apostrophes",
    "boilerplate",
    "chapters",
    "grammar",
    "hidden_text",
    "ocr",
    "package",
    "proofread",
    "rules",
    "spelling",
    "typography",
    "usage",
    "watermarks",
    "whitespace",
]


def all_checkers() -> list[type[Checker]]:
    """Every registered checker class, ordered by report section."""
    return sorted(REGISTRY, key=lambda c: SECTION_ORDER.index(c.section))
