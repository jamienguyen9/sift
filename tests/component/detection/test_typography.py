"""Punctuation and typography checks."""

from __future__ import annotations

from samples import found
from sift.checkers.typography import StraightQuotes


def test_repeated_words(scanned):
    _, _, issues = scanned
    rep = found(issues, "repeat")
    keys = {i.f.group for i in rep}
    assert '"the the"' in keys
    the = next(i for i in rep if i.f.group == '"the the"' and "room" in i.para.text)
    assert the.default and the.original == " the"  # only the duplicate is removed
    for ok in ("bora", "had", "go", "very", "come"):
        assert not any(k.startswith(f'"{ok} ') for k in keys), ok
    emph = next(i for i in rep if "emphasis" in i.para.text)
    assert not emph.default  # crosses <em>: maybe deliberate


def test_quotes(scanned):
    _, _, issues = scanned
    q = found(issues, "quotes")
    wait = next(i for i in q if i.para.text.startswith("“Wait") and i.f.start == 6)
    assert wait.replacement == "”"  # closing after an interrupting dash
    feet = [
        i
        for i in q
        if "5'10" in i.para.text and i.f.start in (i.para.text.index("5'") + 1, i.para.text.index('10"') + 2)
    ]
    assert len(feet) == 2 and all(not i.default for i in feet)
    assert {i.replacement for i in feet} == {"′", "″"}
    tis = next(i for i in q if i.para.text[i.f.start : i.f.start + 4] == "'Tis")
    assert tis.replacement == "’"


def test_ellipsis_and_dashes(scanned):
    _, _, issues = scanned
    el = found(issues, "ellipsis")
    assert any(i.original == "..." and i.default for i in el)
    assert any(i.original == ". . ." and not i.default for i in el)
    four = next(p for p in (i.para for i in el) if "Chicago" in p.text).text.index(". . . .")
    assert not any("Chicago" in i.para.text and four <= i.f.start < four + 7 for i in el)
    assert len(el) == 2
    d = found(issues, "dashes")
    assert {(i.original, i.replacement) for i in d} == {("--", "\u2013"), ("--", "\u2014")}
    assert not any(i.para.text == "-- -- --" for i in d)


def test_missing_space_after_ignores_urls(scanned):
    _, _, issues = scanned
    ms = found(issues, "space_after")
    assert [i.original for i in ms] == ["."] and "ended.Then" in ms[0].para.text


def test_quote_spacing_and_closing_quote(web):
    _, _, issues = web
    qs = found(issues, "quote_space")
    assert [i.f.group for i in qs] == ["space before the closing quote"]
    book = web[0]
    para = next(p for p in book.paragraphs() if p.text.endswith('"') and "technique" in p.text)
    last = list(StraightQuotes().conversions(para))[-1]  # a straight-quote book: part of the book-wide choice
    assert last.replacement == "”" and last.start == len(para.text) - 1


def test_was_was_is_often_right(tmp_path):
    from samples import HEAD, TAIL, scan_chapter

    ch = (
        HEAD
        + "<p>There was nothing graceful about it; all there was was barbarous violence.</p>"
        + "<p>It was a long day. It was was a collective term for such things.</p>"
        + TAIL
    )
    _, issues = scan_chapter(tmp_path / "b.epub", ch)
    was = next(i for i in found(issues, "repeat") if "barbarous" in i.para.text)
    assert not was.default and "often right" in was.f.group  # listed, not ticked
    typo = next(i for i in found(issues, "repeat") if "collective" in i.para.text)
    assert typo.default  # red herring: 'It' is all there is before it


def test_was_was_after_a_clause_stays_unticked(tmp_path):
    from samples import HEAD, TAIL, scan_chapter

    right = [
        "Whoever he was was gone from the valley by then.",
        "Where he was was dark and cold for most of the year.",
        "Who she was was a mystery to all of the others.",
        "That he was was obvious to the others in the room.",
        "All Mr. Smith was was tired after the long road.",
        "Whoever was was gone by the time the others came.",
    ]
    _, issues = scan_chapter(tmp_path / "b.epub", HEAD + "".join(f"<p>{t}</p>" for t in right) + TAIL)
    assert len(found(issues, "repeat")) == len(right) and not [i for i in found(issues, "repeat") if i.default]


def test_spaced_hyphen_as_a_dash_any_case():
    from sift.checkers.typography import DashSpacing

    rx = DashSpacing.rx
    hit = [
        "a fine - Nephis saw",
        "and I - all of us",
        "Valor - were",
        "done. - not to",
        "stop,” - then",
        "light- There was",
    ]
    miss = ["3 - 2", "page 4 - 5", "well-known", "pre- and post-war", "self- brewed", "a -- b", "-- -- --"]
    assert all(rx.search(t) for t in hit)
    assert not any(rx.search(t) for t in miss)
