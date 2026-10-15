"""Checks on package metadata (content.opf, toc.ncx)."""

from __future__ import annotations

from sift.checkers.base import PACKAGE, Checker, register
from sift.clean.issues import Finding
from sift.common.textutil import normalize_lang


@register
class LanguageTag(Checker):
    """'en_US' is not a valid language tag; it should be 'en-US'."""

    id, section, title = "lang_tag", PACKAGE, "Invalid language tag"
    meta_ok = True

    def check(self, para):
        if para.role == "lang":
            fixed = normalize_lang(para.text)
            yield Finding(
                0,
                len(para.text),
                fixed,
                f"{para.text.strip()} → {fixed}",
                f"{para.doc.label}: language “{para.text.strip()}” should be written “{fixed}”",
            )
