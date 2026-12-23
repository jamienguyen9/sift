"""Optional grammar checking through LanguageTool (needs Java or a server)."""

from __future__ import annotations

import bisect
import time
from collections import defaultdict
from typing import Any, Iterator

from sift.checkers.base import GRAMMAR, Checker, register
from sift.clean.issues import Finding
from sift.common.config import Config
from sift.common.textutil import WORD_RX, at_sentence_start
from sift.epub.book import Paragraph


@register
class Grammar(Checker):
    """Optional LanguageTool check, in chunks of 18 KB or less. Only SAFE_RULES and WORD_RULES are ticked."""

    id, section, title, default_selected = "grammar", GRAMMAR, "Grammar", False
    # Rules that repeat other checkers or misfire on fiction.
    NOISY = {
        "WHITESPACE_RULE",
        "COMMA_PARENTHESIS_WHITESPACE",
        "EN_QUOTES",
        "DOUBLE_PUNCTUATION",
        "ENGLISH_WORD_REPEAT_RULE",
        "ELLIPSIS",
        "DASH_RULE",
        "EN_UNPAIRED_QUOTES",
        "EN_UNPAIRED_BRACKETS",
        "UPPERCASE_SENTENCE_START",
        "PUNCTUATION_PARAGRAPH_END",
        "SENTENCE_WHITESPACE",
        "TOO_LONG_SENTENCE",
        "ENGLISH_WORD_REPEAT_BEGINNING_RULE",
        "EN_CONTRACTION_SPELLING",
        "MULTIPLICATION_SIGN",
        "WORD_CONTAINS_UNDERSCORE",
    }
    NOISY_CATEGORIES = {"TYPOS", "CASING", "STYLE", "REDUNDANCY", "TYPOGRAPHY"}
    # Style, not errors: commas in compound sentences, 'Yes Yes', 'Heh heh', 'couldn't not know', 'mid-air'.
    STYLE_RULES = {
        "COMMA_COMPOUND_SENTENCE",
        "COMMA_COMPOUND_SENTENCE_2",
        "SENT_START_CONJUNCTIVE_LINKING_ADVERB_COMMA",
        "MISSING_COMMA_AFTER_INTRODUCTORY_PHRASE",
        "PRP_COMMA",
        "FINAL_ADVERB_COMMA",
        "NEITHER_NOR_SUPERFLUOUS_COMMA",
        "THE_JJR_THE_MORE_COMMA",
        "NO_COMMA_BEFORE_INDIRECT_QUESTION",
        "OK_OK_COMMA",
        "UH_UH_COMMA",
        "INTERJECTIONS_PUNCTUATION",
        "DOUBLE_NEGATIVE",
    }
    STYLE_PREFIXES = ("EN_COMPOUNDS_",)
    # One wrong verb form, right on real books: 'casted', 'didn't had', 'did she left', 'didn't knew'.
    SAFE_RULES = {"CASTED", "DID_BASEFORM", "DID_PAST", "AUXILIARY_DO_WITH_INCORRECT_VERB_FORM"}
    # One word mistaken for another, right on real books; ticked even where LT files it under TYPOS.
    WORD_RULES = {
        "CAUSE_COURSE",
        "LOOSE_LOSE",
        "ALONG_TIME",
        "FAIRED_AS_WELL",
        "FAIRED_BADLY",
        "THOUGH_THOUGHT",
        "US_USE",
        "I_IF",
        "THAT_THAN",
        "INCORRECT_CONTRACTIONS",
        "LETS_LET",
        "ABOUT_ITS_NN",
        "TO_TOO",
        "CONFUSION_WORSE_WORST",
        "YOUR_YOU",
    }
    # Wrong on a real book, so never ticked; still listed although LT files them under TYPOS.
    LISTED_RULES = {"CANT", "SENT_START_THEM", "YOUR_YOU_2"}

    def prepare(self, book, cfg):
        self.results: dict[int, list[Finding]] = defaultdict(list)
        self.enabled = cfg.grammar
        if not cfg.grammar:
            return
        try:
            import language_tool_python as ltp

            tool = (
                ltp.LanguageToolPublicAPI(cfg.lang)
                if cfg.lt_public
                else ltp.LanguageTool(cfg.lang, remote_server=cfg.lt_remote)
                if cfg.lt_remote
                else ltp.LanguageTool(cfg.lang)
            )
        except Exception as e:  # ImportError, missing Java, network
            cfg.warnings.append(f"LanguageTool disabled: {e}")
            self.enabled = False
            return
        sent: list[tuple[float, int]] = []
        try:
            for doc in book.docs:
                for chunk, starts, paras in self._chunks(doc.paragraphs):
                    if cfg.lt_public:  # public API: 20 req/min, 75 KB/min
                        while True:
                            sent = [(t, n) for t, n in sent if time.time() - t < 60]
                            if len(sent) < 18 and sum(n for _, n in sent) + len(chunk) < 70_000:
                                break
                            time.sleep(1)
                        sent.append((time.time(), len(chunk)))
                    for m in tool.check(chunk):
                        self._map(m, chunk, starts, paras, cfg)
        except Exception as e:
            cfg.warnings.append(f"LanguageTool error (partial results): {e}")
        finally:
            try:
                tool.close()
            except Exception:
                pass

    @staticmethod
    def _chunks(paras: list[Paragraph], limit: int = 18_000) -> Iterator[tuple[str, list[int], list[Paragraph]]]:
        """Join paragraphs into text chunks small enough for one request."""
        buf: list[str] = []
        starts: list[int] = []
        ps: list[Paragraph] = []
        size = 0
        for p in paras:
            if size + len(p.text) + 2 > limit and buf:
                yield "\n\n".join(buf), starts, ps
                buf, starts, ps, size = [], [], [], 0
            starts.append(size)
            buf.append(p.text)
            ps.append(p)
            size += len(p.text) + 2
        if buf:
            yield "\n\n".join(buf), starts, ps

    def _map(self, m: Any, chunk: str, starts: list[int], paras: list[Paragraph], cfg: Config) -> None:
        """Turn one LanguageTool match back into a Finding on its paragraph."""

        def g(snake: str, camel: str) -> Any:  # language_tool_python 3.x vs 2.x names
            return getattr(m, snake, getattr(m, camel, None))

        rule, length = g("rule_id", "ruleId"), g("error_length", "errorLength")
        cat = (getattr(m, "category", "") or "").upper()
        word = rule in self.WORD_RULES
        noisy = cat in self.NOISY_CATEGORIES and not (
            word or rule in self.LISTED_RULES or (cat == "TYPOS" and cfg.lt_spelling)
        )
        if rule in self.NOISY or noisy:
            return
        if rule in self.STYLE_RULES or (rule or "").startswith(self.STYLE_PREFIXES):
            return
        if m.offset is None or length is None:
            return
        k = bisect.bisect_right(starts, m.offset) - 1
        if k < 0:
            return
        p, s = paras[k], m.offset - starts[k]
        if s + length > len(p.text) or p.touches_virtual(s, s + length):
            return
        orig = p.text[s : s + length]
        expected = g("matched_text", "matchedText")
        if isinstance(expected, str) and expected and expected != orig:
            return  # offsets drifted (e.g. emoji, characters past U+FFFF): don't guess
        if (
            any(
                w[0].isupper() and not at_sentence_start(p.text, s + i)
                for i, w in ((mm.start(), mm.group()) for mm in WORD_RX.finditer(orig))
            )
            and rule
            and ("CASE" in rule or "AGREEMENT" in rule)
        ):
            return  # names tripping case/agreement rules
        reps = list(getattr(m, "replacements", None) or [])
        rep = reps[0] if reps else None
        safe = rule in self.SAFE_RULES and rep is not None and orig.isalpha() and rep.isalpha()  # one word for one
        tick = safe or (word and rep is not None)
        self.results[id(p)].append(Finding(s, s + length, rep, f"{rule}: “{orig}”", m.message or "", default=tick))

    def check(self, para):
        yield from self.results.get(id(para), [])
