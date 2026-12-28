"""Fixes are right on tricky text, and applying them leaves nothing for a second pass."""

from __future__ import annotations

from collections import Counter

import pytest

from samples import AD_PAGE, HEAD, REAL, RI, TAIL, make_chapters_epub, make_epub, make_messy_epub, make_web_epub
from sift.clean.apply import apply_fixes
from sift.clean.spell import SpellBackend
from sift.common.config import Config
from sift.common.textutil import stray_zero_width, strip_zero_width
from sift.detect.scan import scan
from sift.epub.book import EpubBook
from sift.epub.writer import write_epub

ZWJ, ZWNJ = "\u200d", "\u200c"
FAMILY = "\U0001f468" + ZWJ + "\U0001f469" + ZWJ + "\U0001f467"
RAINBOW = "\U0001f3f3️" + ZWJ + "\U0001f308"


def scanned(path, lang="en"):
    book = EpubBook(path)
    book.load(lang)
    cfg = Config(lang=lang)
    cfg.spell = SpellBackend.create(cfg)
    return book, scan(book, cfg)


def ticked(issues):
    return [i for i in issues if i.default and i.fixable]


def test_emoji_joiners_are_kept():
    text = f"A{ZWNJ}b {FAMILY} and {RAINBOW}{ZWJ}"
    assert strip_zero_width(text) == f"Ab {FAMILY} and {RAINBOW}"  # stray ones go, emoji stay whole
    assert stray_zero_width(FAMILY) == []


def test_a_paragraph_of_emoji_is_not_treated_as_fingerprinted(tmp_path):
    path = make_epub(tmp_path / "e.epub", ch1=HEAD + f"<p>The {FAMILY} and the {RAINBOW} and {FAMILY} came.</p>" + TAIL)
    _, issues = scanned(path)
    assert not [i for i in issues if i.checker.id == "zero_width" and i.para.doc.href.endswith("ch1.xhtml")]


@pytest.mark.parametrize(
    "text", ["See https://example.com/x now.", "Open file.txt or mail bob.smith@example.co.uk now."]
)
def test_addresses_and_file_names_are_not_spelling_mistakes(tmp_path, text):
    _, issues = scanned(make_epub(tmp_path / "a.epub", ch1=HEAD + f"<p>{text}</p>" + TAIL))
    assert not [i for i in issues if i.checker.id == "spelling" and i.para.doc.href.endswith("ch1.xhtml")]


def test_trailing_space_hidden_behind_zero_width_is_caught_at_once(tmp_path):
    zw = "\u200c"
    ch = HEAD + "".join(f"<p>Line{zw} {k}{zw} of{zw} text.{zw} {zw}</p>" for k in range(5)) + TAIL
    book, issues = scanned(make_epub(tmp_path / "z.epub", ch1=ch))
    apply_fixes(ticked(issues), book)
    write_epub(book, tmp_path / "out.epub")
    _, again = scanned(tmp_path / "out.epub")
    assert not [i for i in ticked(again) if i.para.doc.href.endswith("ch1.xhtml")]


def test_no_dangling_space_before_cut_watermark(tmp_path):
    ch = HEAD + "<p>He left the land.Read more chapter on NovelFull</p>" + TAIL
    book, issues = scanned(make_epub(tmp_path / "w.epub", ch1=ch))
    apply_fixes(ticked(issues), book)
    para = next(p for d in book.docs for p in d.paragraphs if p.text.startswith("He left"))
    assert "".join(para.block.itertext()) == "He left the land."


@pytest.mark.parametrize("maker", ["main", "ri", "web", "messy", "chapters", "real", "ad"])
def test_applying_the_default_fixes_leaves_nothing_ticked(tmp_path, maker):
    path = {
        "main": lambda p: make_epub(p),
        "ri": lambda p: make_epub(p, ch1=RI),
        "web": make_web_epub,
        "messy": make_messy_epub,
        "chapters": make_chapters_epub,
        "real": lambda p: make_epub(p, ch1=REAL),
        "ad": lambda p: make_epub(p, ch1=AD_PAGE),
    }[maker](tmp_path / "b.epub")
    book, issues = scanned(path)
    apply_fixes(ticked(issues), book)
    write_epub(book, tmp_path / "out.epub")
    _, again = scanned(tmp_path / "out.epub")
    left = Counter((i.checker.id, i.f.group) for i in ticked(again))
    assert not left, left


@pytest.mark.parametrize("maker", ["real", "web"])
def test_converting_a_straight_quote_book_leaves_nothing_ticked(tmp_path, maker):
    path = {"real": lambda p: make_epub(p, ch1=REAL), "web": make_web_epub}[maker](tmp_path / "b.epub")
    book, issues = scanned(path)
    whole = [i for i in issues if i.f.op == "convert_quotes"]
    assert len(whole) == 1
    apply_fixes(ticked(issues) + whole, book)
    write_epub(book, tmp_path / "out.epub")
    _, again = scanned(tmp_path / "out.epub")
    assert not [i for i in again if i.f.op == "convert_quotes"]  # now a curly-quote book
    left = Counter((i.checker.id, i.f.group) for i in ticked(again))
    assert not left, left
