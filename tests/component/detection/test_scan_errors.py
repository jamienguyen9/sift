"""Conversion leftovers: hyphenation, mojibake, OCR l/I swaps."""

from __future__ import annotations

from samples import found


def test_hyphenation_red_herrings(scanned):
    _, _, issues = scanned
    hy = found(issues, "hyphenation")
    origs = {i.original for i in hy}
    assert "First- and" not in origs and "I- I" not in origs and "go- going" not in origs
    inside = next(i for i in hy if i.original == "in- side")
    assert inside.replacement == "inside" and inside.default
    ash = next(i for i in hy if i.original == "Ash- worth")
    assert ash.replacement == "Ashworth" and ash.default and "elsewhere in the book" in ash.f.group


def test_mojibake_repaired(web):
    _, _, issues = web
    mj = found(issues, "mojibake")
    assert len(mj) == 1 and mj[0].replacement.endswith("Damnation.’")


def test_ocr_l_for_i(web):
    _, _, issues = web
    fixes = {(i.original, i.replacement) for i in found(issues, "ocr_l_i")}
    assert {("ln", "In"), ("lsland", "Island"), ("lt", "It")} <= fixes
    assert not found(issues, "spelling", key="lsland")


def test_dash_in_born_digital_book(web):
    _, _, issues = web
    hy = found(issues, "hyphenation")
    assert any(i.original == "him- drowning" and i.replacement == "him\u2014drowning" for i in hy)


def test_bracket_read_from_an_f(tmp_path):
    from samples import HEAD, TAIL, scan_chapter

    ch = (
        HEAD
        + "<p>It was causing a lot of trouble [or the outpost in the hills.</p>"
        + "<p>A blue window opened and read [or the guild] in small letters.</p>"  # red herring: it closes
        + TAIL
    )
    _, issues = scan_chapter(tmp_path / "b.epub", ch)
    hits = found(issues, "ocr_bracket")
    assert [i.replacement for i in hits] == ["for"] and "outpost" in hits[0].para.text and not hits[0].default


def test_period_read_from_a_comma(tmp_path):
    from samples import HEAD, TAIL, scan_chapter

    ch = (
        HEAD
        + "<p>There was no counter of shadow fragments. instead, the fiend grew.</p>"
        + "<p>He packed the rope, the lamp, etc. and left at dawn with the others.</p>"  # red herring
        + "<p>He packed the rope. And he left at dawn with all of the others.</p>"  # red herring: capital
        + TAIL
    )
    _, issues = scan_chapter(tmp_path / "b.epub", ch)
    hits = found(issues, "ocr_period")
    assert [i.replacement for i in hits] == [","] and "fragments" in hits[0].para.text and not hits[0].default


def test_mojibake_a_grave_before_two_spaces(tmp_path):
    from samples import HEAD, TAIL, scan_chapter

    ch = (
        HEAD
        + "<p>A sense of d\u00e9j\u00c3  vu overcame him.</p>"
        + "<p>Red herring: A MA\u00c7\u00c3  and an irm\u00e3  were there.</p>"
        + TAIL
    )
    issues = scan_chapter(tmp_path / "t.epub", ch)[1]
    assert [(i.original, i.replacement, i.default) for i in found(issues, "mojibake")] == [
        ("\u00c3  ", "\u00e0 ", True)
    ]


def test_a_lost_a_grave_in_a_garbled_word(tmp_path):
    from samples import HEAD, TAIL, scan_chapter

    ch = HEAD + "<p>A sense of d\u00c3\u00a9j\u00c3  vu overcame him.</p>" + TAIL
    issues = scan_chapter(tmp_path / "t.epub", ch)[1]
    assert [i.replacement for i in found(issues, "mojibake")] == ["d\u00e9j\u00e0 "]
