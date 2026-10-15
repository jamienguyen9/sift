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
