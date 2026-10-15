"""Cases found by running Sift on real books, each with a red herring."""

from __future__ import annotations

import pytest

from samples import AD_PAGE, HEAD, REAL, TAIL, found, scan_chapter
from sift.checkers.typography import StraightQuotes
from sift.clean.apply import apply_fixes
from sift.common.textutil import EM_DASH, stray_zero_width


@pytest.fixture()
def real(tmp_path):
    book, issues = scan_chapter(tmp_path / "real.epub", REAL)
    return book, [i for i in issues if i.para.doc.href.endswith("ch1.xhtml")]


def _in(issues, needle):
    return [i for i in issues if needle in i.para.text]


def test_single_quote_after_a_number_stays_single(real):
    _, issues = real
    q = _in(found(issues, "quotes"), "813'")
    assert [i.replacement for i in q] == ["’"] and not q[0].default


def test_spaced_quotes_pair_up(real):
    _, issues = real
    close = _in(found(issues, "quotes"), "attacked me!")
    assert any(i.original == ' "' and i.f.group == "space before a closing quote" and i.default for i in close)
    opening = _in(found(issues, "quotes"), "Let Aiflor")
    assert any(i.original == '" ' and i.f.group == "space after an opening quote" and i.default for i in opening)
    odd = _in(found(issues, "quotes"), "He muttered")  # one quote only: can't tell
    assert [i.replacement for i in odd] == [None]


def test_quoted_number_is_a_quote_and_90s_an_elision(real):
    book, _ = real
    para = next(p for p in book.paragraphs() if "'1'" in p.text)
    q = {f.start: f for f in StraightQuotes().conversions(para)}
    assert q[para.text.index("'1'")].replacement == "‘"
    assert q[para.text.index("'90s")].replacement == "’"


def test_space_before_possessive_s(real):
    _, issues = real
    s = _in(found(issues, "quotes"), "Fool 's")
    assert len(s) == 1 and s[0].original == " '" and s[0].default


def test_straight_quote_book_gets_one_book_wide_choice(real):
    book, issues = real
    q = found(issues, "quotes")
    whole = [i for i in q if i.f.op == "convert_quotes"]
    assert len(whole) == 1 and not whole[0].default
    assert not [i for i in q if i.f.group.startswith("straight ") and "dropped h" not in i.f.group]  # inside it
    assert {i.f.group for i in q if i.default and i.fixable} == {
        "space before a closing quote",
        "space after an opening quote",
        "space before 's",
    }
    apply_fixes([i for i in issues if i.default and i.fixable] + whole, book)
    para = next(p for p in book.paragraphs() if "Officers" in p.text)
    assert "".join(para.block.itertext()) == "“Officers! A criminal attacked me!” Klein shouted with great skill."
    catalogue = next(p for p in book.paragraphs() if "813" in p.text)
    assert "813'.54" in "".join(catalogue.block.itertext())  # ambiguous: left alone
    wm = next(p for p in book.paragraphs() if p.text.startswith("She sighed"))
    assert "".join(wm.block.itertext()) == "She sighed."  # the watermark cut still wins


def test_word_joiner_next_to_a_dash_is_kept(real):
    _, issues = real
    assert stray_zero_width(f"excellent\ufeff{EM_DASH}but") == []
    assert stray_zero_width("mid\ufeffdle") == [3]  # red herring: inside a word it goes
    glued = _in(issues, "excellent")
    assert not [i for i in glued if i.checker.id in ("stray", "zero_width")]
    assert _in(found(issues, "stray"), "mid\ufeffdle")


def test_next_chapter_watermark_removed_whole(real):
    book, issues = real
    wm = _in(found(issues, "watermark"), "She sighed")
    assert [i.original for i in wm] == ["Read the next chapter on our vipnovel.com"]
    assert not _in(found(issues, "space_after"), "She sighed")  # no space added before the cut
    apply_fixes([i for i in issues if i.default and i.fixable], book)
    assert "".join(wm[0].para.block.itertext()) == "She sighed."


def test_prefix_hyphen_is_kept(real):
    _, issues = real
    hy = _in(found(issues, "hyphenation"), "self- brewed")
    assert [(i.replacement, i.default) for i in hy] == [("self-brewed", True)]


def test_rn_read_as_m_is_ticked_and_names_are_not(real):
    _, issues = real
    sp = found(issues, "spelling")
    ocr = [i for i in sp if i.original == "indiscemibly"]
    assert ocr and ocr[0].replacement == "indiscernibly" and ocr[0].default
    assert not [i for i in sp if i.original in ("Tumer", "Morettis")]  # a name, a name's plural


def test_split_paragraph_ticked_only_when_the_rest_is_a_short_ending(real):
    _, issues = real
    sp = found(issues, "split_para")
    eat = _in(sp, "as much as he")
    assert len(eat) == 1 and eat[0].default
    verse = _in(sp, "promises to keep")  # line after line runs on: verse, left unticked
    assert verse and not any(i.default for i in verse)


def test_ad_page_is_removed(tmp_path):
    book, issues = scan_chapter(tmp_path / "ad.epub", AD_PAGE)
    ad = found(issues, "ad_page")
    assert len(ad) == 1 and ad[0].f.op == "remove_doc" and ad[0].default
    href = ad[0].para.doc.href
    apply_fixes([i for i in issues if i.default and i.fixable], book)
    assert href not in book.spine


def test_one_mention_of_an_app_is_not_an_ad_page(tmp_path):
    page = HEAD + "<p>He told her to download our app, then read light novels all night.</p>" + TAIL
    _, issues = scan_chapter(tmp_path / "app.epub", page)
    assert not found(issues, "ad_page")


def test_word_joiner_before_a_dash_in_the_next_element_is_kept(tmp_path):
    zw = "\u200b"
    body = HEAD + f"<p>It{zw} was{zw} fine{zw} and{zw} more\ufeff<em>\u2014</em>so it was.</p>" + TAIL
    book, issues = scan_chapter(tmp_path / "edge.epub", body)
    strip = [i for i in issues if i.f.op == "strip_invisible"]
    assert strip
    apply_fixes(strip, book)
    text = "".join(strip[0].para.block.itertext())
    assert zw not in text and "more\ufeff\u2014so" in text


SLIPS = (
    "sed shud evrything thot rememir importint becaus experimint frend nervus alredy hert werds "
    "puzzels bandiges nerse hospitil headake slappd brithday docter pockit testor probaly pictur "
    "littel wantid riport serprised differnt stoopid theripy composishuns espeshully skratched peculier "
    "doller packiges enuff"
).split()
CHARLIE = "".join(
    f"<p>Dr Strauss {a} I {b} rite down {c} about the {d} and it was very hard for me today.</p>"
    for a, b, c, d in zip(SLIPS[0::4], SLIPS[1::4], SLIPS[2::4], SLIPS[3::4])
)


def test_a_chapter_that_misspells_on_purpose_is_one_group(tmp_path):
    _, issues = scan_chapter(tmp_path / "charlie.epub", HEAD + CHARLIE + TAIL)
    sp = found(issues, "spelling")
    keys = {i.f.group for i in sp}
    assert len(keys) == 1 and next(iter(keys)).startswith("misspelled on purpose")
    assert {i.original for i in sp} >= {"sed", "shud", "thot", "becaus"} and len(sp) >= 30


def test_a_few_typos_stay_one_group_per_word(real):
    _, issues = real
    assert not [i for i in found(issues, "spelling") if "on purpose" in i.f.group]
