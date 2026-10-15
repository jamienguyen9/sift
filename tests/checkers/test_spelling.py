"""Spelling: names, dialect, foreign words, sounds, UK spelling and real typos."""

from __future__ import annotations

import pytest

from samples import found


def test_names_are_not_flagged(scanned):
    _, _, issues = scanned
    flagged = {i.f.group for i in found(issues, "spelling")}
    for name in ("hermione", "fenwick", "pierre", "ashworth"):
        assert name not in flagged, name


def test_real_misspelling_flagged_with_suggestion_unselected(scanned):
    _, _, issues = scanned
    hits = found(issues, "spelling", key="recieve")
    assert len(hits) == 2 and hits[0].replacement == "receive" and not hits[0].default


def test_single_sentence_start_unknown_is_reported_as_possible_name(scanned):
    _, _, issues = scanned
    hits = found(issues, "spelling", key="zarquon")
    assert hits and "could be a name" in hits[0].f.message and not hits[0].default


@pytest.mark.parametrize(
    "word",
    [
        "bonjour",
        "sacré",
        "bleu",
        "gemütlichkeit",
        "lookin",
        "nothin",
        "doin",
        "hmmmm",
        "shhh",
        "nooooo",
        "iv",
        "café",
        "naïve",
        "beau",
        "tiful",
        "beautiful",
        "glorbix",
        "xiv",
        "tis",
    ],
)
def test_red_herrings_not_spell_flagged(scanned, word):
    _, _, issues = scanned
    assert word not in {i.f.group for i in found(issues, "spelling")}


def test_name_aware_spelling(web):
    _, _, issues = web
    sp = {i.f.group: i for i in found(issues, "spelling")}
    assert sp["npehis"].replacement == "Nephis"  # the book's own name beats the dictionary
    assert sp["sait"].replacement == "Saint" and "name" in sp["sait"].f.message
    leamed = sp["leamed"]  # the key stays the bare word: pressing i ignores exactly that word
    assert leamed.replacement == "learned" and leamed.default and "OCR" in leamed.f.message
    for ok in ("nephis", "glorps", "bloodred", "wha", "stro"):  # glorps: plural of a book word
        assert ok not in sp, ok


def test_onomatopoeia_uk_spelling_and_censoring(ri):
    _, _, issues = ri
    rep = {i.f.group for i in found(issues, "repeat")}
    assert '"the the"' in rep and not any("crack" in k for k in rep)  # recurring 'crack crack' = style
    sp = {i.f.group for i in found(issues, "spelling")}
    assert "occured" in sp
    for ok in (
        "recognised",
        "demeanour",
        "metre",
        "offence",
        "marvellous",
        "unrecognisable",
        "cking",
        "guh",
        "piak",
        "hahahaha",
        "strategize",
        "km",
    ):
        assert ok not in sp, ok


@pytest.mark.parametrize("typo, fix", [("dessicated", "desiccated"), ("accomodate", "accommodate")])
def test_doubled_letter_slips_get_a_suggestion(typo, fix):
    from sift.clean.spell import SpellBackend
    from sift.common.config import Config
    from sift.common.textutil import doublings

    assert SpellBackend.create(Config(lang="en")).suggest(typo) == fix
    assert "bananas" not in doublings("banana")  # red herring: only doubling, never new letters


def test_ignore_form_matches_what_the_checker_compares():
    from sift.checkers.spelling import ignore_form

    assert ignore_form("Zar\u200bquon") == "zarquon" and ignore_form("O’Brien") == "o'brien"
