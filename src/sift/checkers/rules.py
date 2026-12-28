"""Your own find-and-replace rules (rules.toml) as a checker: one review group per rule."""

from __future__ import annotations

from sift.checkers.base import RULES, Checker, register
from sift.clean.issues import Finding, Op
from sift.clean.rules import matches
from sift.epub.metadata import read_metadata
from sift.epub.xmlutil import removable


@register
class UserRules(Checker):
    """Runs every rule that applies to this book; each rule is its own group."""

    id, section, title = "user_rule", RULES, "Your rule"
    meta_ok = True  # titles and contents labels, for rules with titles = true
    priority = 45  # your rules win over built-in fixes on the same text

    def prepare(self, book, cfg):
        title = read_metadata(book).title
        self.rules = [r for r in cfg.rules if r.applies_to(title, book.path.name)]

    def restore(self, book, cfg):
        self.prepare(book, cfg)  # applying a rule needs the rules themselves

    def check(self, para):
        yield from self.check_text(para, para.text, para.virtual)

    def check_text(self, para, text, virtual):
        """The findings for text, which is the paragraph's own or what it will be after other fixes."""
        if para.role in ("lang", "author"):
            return
        for rule in self.rules:
            if para.meta and not rule.titles:
                continue
            for start, end, replacement in matches(rule, text, virtual):
                if rule.remove_paragraph:
                    if para.meta:
                        continue  # never remove a title; use a replace rule for those
                    op = Op.REMOVE_BLOCK if removable(para.block) else Op.NOTE
                    msg = f"Your rule “{rule.name}” removes this paragraph"
                    yield Finding(start, end, None, rule.name, msg, op=op, default=rule.selected)
                else:
                    msg = f"Your rule “{rule.name}”: “{text[start:end]}” → “{replacement}”"
                    yield Finding(start, end, replacement, rule.name, msg, default=rule.selected)
