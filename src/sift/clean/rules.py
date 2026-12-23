"""Your own fix rules: find-and-replace patterns in ~/.config/sift/rules.toml.
Each [[rule]] is a group in the review ("Your rules"). EXAMPLE below shows every option."""

from __future__ import annotations

import fnmatch
import importlib
import re
import tomllib
from dataclasses import asdict, dataclass, field
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING, Any, Collection, Iterable, Iterator, Optional, Sequence

from sift.common.config import config_dir
from sift.common.constants import V_BREAK, V_OBJECT
from sift.common.textutil import ZERO_WIDTH_RX

if TYPE_CHECKING:
    from sift.epub.book import EpubBook

Para = tuple[str, str, bool, Collection[int]]  # (where, text, is_title, virtual offsets)

sre_parse: Optional[ModuleType]
try:
    sre_parse = importlib.import_module("re._parser")  # private to Python: may move one day
except ImportError:  # pragma: no cover
    sre_parse = None

KEYS = {
    "name": str,
    "find": str,
    "replace": str,
    "regex": bool,
    "ignore_case": bool,
    "whole_word": bool,
    "selected": bool,
    "remove_paragraph": bool,
    "titles": bool,
    "books": list,
}

EXAMPLE = """\
# Sift rules: your own find-and-replace fixes. Each [[rule]] shows up as a group in the
# review screen (section "Your rules") and is used by unattended cleaning too.
#
#   name             label in the review (default: the find text)
#   find             text to look for (required)
#   replace          what to put instead; "" or leaving it out deletes the match
#   regex            true: find is a regular expression; replace can use \\1 or \\g<name>
#   ignore_case      true: "TL Note" also matches "tl note"
#   whole_word       true: "Gu" matches the word Gu, not the start of "Guard"
#   selected         false: listed in the review but not ticked (default true)
#   remove_paragraph true: delete paragraphs that are nothing but one match (like credit lines);
#                    end the pattern at the sentence ([^.!?]*[.!?]) rather than with .* (anything)
#   titles           true: also fix chapter titles and contents labels (default: body text only)
#   books            only in books whose title or file name matches one of these patterns
#
# Edit this file in Sift (press u in the library) to try rules as you type.

[[rule]]
name = "Translator notes in brackets"
find = '\\s*\\[(?:TL|T/N|TN|Translator)(?:\\s*note)?\\s*:[^\\]]*\\]'
regex = true
ignore_case = true

[[rule]]
name = "Please support the translator"
find = 'please support (?:the|our) (?:translator|translation)s?[^.!?]*[.!?]*'
regex = true
ignore_case = true
remove_paragraph = true   # only paragraphs that say nothing else: story text is never removed

# A spelling one series always gets wrong (only in books whose title starts with "Reverend"):
# [[rule]]
# name = "Gu Master"
# find = "Gu master"
# replace = "Gu Master"
# whole_word = true
# books = ["Reverend*"]
"""


class RuleError(ValueError):
    """A rule that can't be used, with a message for the user."""


@dataclass
class Rule:
    """One find-and-replace rule."""

    name: str
    find: str
    replace: str = ""
    regex: bool = False
    ignore_case: bool = False
    whole_word: bool = False
    selected: bool = True
    remove_paragraph: bool = False
    titles: bool = False
    books: list[str] = field(default_factory=list)
    rx: re.Pattern = field(default=re.compile(""), repr=False, compare=False)  # set in __post_init__
    warning: str = field(default="", repr=False, compare=False)  # e.g. a pattern that may be very slow

    def __post_init__(self) -> None:
        pattern = self.find if self.regex else re.escape(self.find)
        if self.whole_word:
            pattern = rf"(?<!\w)(?:{pattern})(?!\w)"
        try:
            self.rx = re.compile(pattern, re.IGNORECASE if self.ignore_case else 0)
        except re.error as e:
            raise RuleError(f"find is not a valid regular expression ({e})") from None
        if self.regex and nested_repeat(self.find):
            self.warning = (
                "a repeat inside a repeat, like (a+)+, can make matching take hours on a long paragraph "
                "(Sift would seem frozen); write it with one repeat if you can"
            )
        if self.regex and not self.remove_paragraph:
            try:
                self.rx.sub(self.replace, "")  # Python checks \1 and \g<name> references here
            except (re.error, IndexError) as e:
                raise RuleError(f"replace uses a group the pattern doesn't have ({e})") from None

    def fingerprint(self) -> dict:
        """The settings that change scan results (for the saved-scan key)."""
        data = asdict(self)
        data.pop("rx")
        data.pop("warning")
        return data

    def applies_to(self, title: str, file_name: str) -> bool:
        """True if the rule is for every book, or one of its `books` patterns matches."""
        if not self.books:
            return True
        names = [title.casefold(), file_name.casefold()]
        return any(fnmatch.fnmatchcase(n, p.casefold()) for p in self.books for n in names)


def nested_repeat(pattern: str) -> bool:
    """True if a repeated part of the pattern itself repeats freely, the shape that can make
    Python's regex engine backtrack for ages ("catastrophic backtracking")."""
    if sre_parse is None:
        return False
    try:
        items = sre_parse.parse(pattern)
    except (re.error, RecursionError):
        return False
    return _nested(items, False, sre_parse)


def _nested(items: Iterable[tuple[Any, Any]], inside: bool, sp: ModuleType) -> bool:
    for op, av in items:
        if op in (sp.MAX_REPEAT, sp.MIN_REPEAT):
            low, high, sub = av
            free = high == sp.MAXREPEAT or high >= 10
            if (free and inside) or _nested(sub, inside or free, sp):
                return True
        elif op == sp.SUBPATTERN:
            if _nested(av[-1], inside, sp):
                return True
        elif op == sp.BRANCH:
            if any(_nested(b, inside, sp) for b in av[1]):
                return True
    return False  # atomic groups and possessive repeats (a++) never backtrack: safe


def rules_file() -> Path:
    """~/.config/sift/rules.toml"""
    return config_dir() / "rules.toml"


def parse_rules(text: str, label: str = "rules.toml") -> tuple[list[Rule], list[str]]:
    """Rules from TOML text, plus a message for each problem (bad rules are skipped)."""
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        return [], [f"{label}: {e}"]
    unknown_top = set(data) - {"rule"}
    problems = [f"{label}: unknown section(s) {', '.join(sorted(unknown_top))} (use [[rule]])"] if unknown_top else []
    entries = data.get("rule", [])
    if not isinstance(entries, list):
        return [], problems + [f"{label}: write each rule as [[rule]]"]
    rules = []
    for k, entry in enumerate(entries, 1):
        name = entry.get("name") if isinstance(entry, dict) else None
        where = f'{label} rule {k} ("{name}")' if isinstance(name, str) and name else f"{label} rule {k}"
        try:
            if not isinstance(entry, dict):
                raise RuleError("must be a table of settings")
            unknown = set(entry) - set(KEYS)
            if unknown:
                raise RuleError(f"unknown setting(s): {', '.join(sorted(unknown))}")
            for key, kind in KEYS.items():
                if key in entry and not isinstance(entry[key], kind):
                    expected = {bool: "true or false", str: "text in quotes", list: 'a list, like ["Reverend*"]'}
                    raise RuleError(f"{key} must be {expected[kind]}")
            if not entry.get("find"):
                raise RuleError('needs find = "text to look for"')
            if not all(isinstance(b, str) for b in entry.get("books", [])):
                raise RuleError('books must be a list of names, like ["Reverend*"]')
            rules.append(Rule(**{"name": entry["find"][:40], **entry}))
        except (RuleError, TypeError) as e:
            problems.append(f"{where}: {e}")
    return rules, problems


def load_rules(path: Optional[Path] = None) -> tuple[list[Rule], list[str]]:
    """Rules from rules.toml (none if the file doesn't exist), plus problems."""
    path = path or rules_file()
    if not path.is_file():
        return [], []
    try:
        return parse_rules(path.read_text("utf-8"), path.name)
    except (OSError, UnicodeDecodeError) as e:
        return [], [f"{path.name}: {e}"]


# Matching

PARA_JUNK = " \t\u00a0" + V_BREAK + V_OBJECT


def matches(rule: Rule, text: str, virtual: Collection[int] = ()) -> list[tuple[int, int, Optional[str]]]:
    """(start, end, replacement) for each change, or one (0, len, None) when remove_paragraph matches
    the whole paragraph. Zero-width characters are ignored, a deletion takes one space with it
    ("a [TL] b" -> "a b"), and no change covers a <br> or image (offsets in virtual)."""
    # building the offsets per character is slow: only do it when there is something to skip
    hidden = ZERO_WIDTH_RX.search(text) is not None
    keep = [i for i, ch in enumerate(text) if not ZERO_WIDTH_RX.match(ch)] if hidden else range(len(text))
    if rule.remove_paragraph:
        core = ("".join(text[i] for i in keep) if hidden else text).strip(PARA_JUNK)
        m = rule.rx.match(core)
        return [(0, len(text), None)] if core and m and m.end() == len(core) else []
    out: list[tuple[int, int, Optional[str]]] = []
    for run in _runs(keep, virtual):  # each stretch between <br>s matched on its own, like a line
        view = "".join(text[i] for i in run) if hidden or virtual else text  # without zero-width characters
        if not (rule.regex or rule.ignore_case) and rule.find not in view:
            continue  # much faster than the pattern, and most paragraphs have no match
        for m in rule.rx.finditer(view):
            if m.start() == m.end():
                continue
            start, end = run[m.start()], run[m.end() - 1] + 1
            replacement = m.expand(rule.replace) if rule.regex else rule.replace
            if not replacement:
                if end < len(text) and text[end] == " " and (start == 0 or text[start - 1] in " " + V_BREAK):
                    end += 1
                elif start > 0 and text[start - 1] == " " and (end == len(text) or not text[end].isalnum()):
                    start -= 1
            out.append((start, end, replacement))
    return out


def _runs(keep: Sequence[int], virtual: Collection[int]) -> list[Sequence[int]]:
    """Split the kept offsets into runs at each virtual character (<br>, image), which joins no run."""
    if not virtual:
        return [keep]
    runs: list[list[int]] = [[]]
    for i in keep:
        if i in virtual:
            runs.append([])
        else:
            runs[-1].append(i)
    return [r for r in runs if r]


def try_rules(rules: list[Rule], text: str) -> tuple[str, list[tuple[int, int, Optional[str], str]]]:
    """Apply rules to a sample text; earlier rules win overlaps.
    Returns (result, changes), each change (start, end, replacement, rule name)."""
    taken: list[tuple[int, int, Optional[str], str]] = []
    for rule in rules:
        for start, end, rep in matches(rule, text):
            if all(end <= s or start >= e for s, e, _, _ in taken):
                taken.append((start, end, rep, rule.name))
    taken.sort()
    if any(rep is None for _, _, rep, _ in taken):
        return "", taken  # the whole paragraph is removed
    out, pos = [], 0
    for start, end, rep, _ in taken:
        out += [text[pos:start], rep or ""]
        pos = end
    return "".join(out) + text[pos:], taken


def write_example() -> Path:
    """Create rules.toml with the example rules (never overwrites an existing file)."""
    path = rules_file()
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(EXAMPLE, "utf-8")
    return path


# Trying rules on a whole book


def book_paragraphs(book: EpubBook) -> Iterator[Para]:
    """(where, text, is_title, virtual offsets) for every paragraph of a loaded EpubBook."""
    for doc in book.docs:
        for p in doc.paragraphs:
            if p.role not in ("lang", "author"):
                yield f"{doc.label} ¶{p.index + 1}", p.text, p.meta, p.virtual


@dataclass
class RuleReport:
    """What one rule would change in a book."""

    rule: Rule
    applies: bool  # False if the rule's `books` patterns exclude this book
    count: int = 0
    examples: list[str] = field(default_factory=list)  # a few "where: …before [old → new] after…"


def report(
    rules: list[Rule], title: str, file_name: str, paragraphs: Iterable[Para], max_examples: int = 3
) -> list[RuleReport]:
    """Count each rule's matches in paragraphs, given as (where, text, is_title, virtual offsets):
    the scan's matches on the text as it is. Cleaning can find more, in text other fixes change."""
    reports = [RuleReport(r, r.applies_to(title, file_name)) for r in rules]
    for where, text, is_title, virtual in paragraphs:
        for rep in reports:
            if not rep.applies or (is_title and not rep.rule.titles) or (is_title and rep.rule.remove_paragraph):
                continue
            for start, end, new in matches(rep.rule, text, virtual):
                rep.count += 1
                if len(rep.examples) < max_examples:
                    before = text[max(0, start - 30) : start].replace(V_BREAK, " ")
                    after = text[end : end + 30].replace(V_BREAK, " ")
                    if new is None:
                        shown = " ".join(text.replace(V_BREAK, " ").split())
                        rep.examples.append(f"{where}: [removed: {shown[:70]}{'…' if len(shown) > 70 else ''}]")
                    else:
                        rep.examples.append(f"{where}: …{before}[{text[start:end]} → {new}]{after}…")
    return reports
