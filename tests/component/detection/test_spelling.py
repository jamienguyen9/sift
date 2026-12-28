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
    sait = found(issues, "name_variant", "Sait")  # a book name one letter off: listed once, with both counts
    assert "sait" not in sp and sait[0].replacement == "Saint" and "“Saint” 26×" in sait[0].f.group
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


def test_split_up_words_are_not_ocr_fixed(tmp_path):
    from samples import HEAD, TAIL, scan_chapter

    # styled text broken up with spaces: 'dr eam' is 'dream', not a misread 'earn'
    ch = (
        HEAD
        + "<p>He spoke. Your mastery over the dr eam is not enough, and that was all it said to him then.</p>"
        + "<p>The old voice went on. Because he was b orn in the tragedy he can finish it in the end.</p>"
        + "<p>She walked on. He leamed the truth about the city from the others who had stayed behind.</p>"
        + TAIL
    )
    _, issues = scan_chapter(tmp_path / "b.epub", ch)
    sp = {i.f.group: i for i in found(issues, "spelling")}
    for part in ("eam", "orn"):  # still listed, but never ticked, and no half-fix to tick by hand
        assert not sp[part].default and sp[part].replacement is None, part
    assert sp["leamed"].default and sp["leamed"].replacement == "learned"  # red herring: a real misread stays ticked


def test_dictionary_suggestion_only_worked_out_when_used(tmp_path, monkeypatch):
    from samples import CH1, HEAD, TAIL, scan_chapter
    from sift.clean import spell

    asked = []
    original = spell.SpellBackend.suggest
    monkeypatch.setattr(spell.SpellBackend, "suggest", lambda self, w: asked.append(w) or original(self, w))
    ch1 = CH1.replace(TAIL, "") + "<p>The sky turned bloodred over the recieve tower.</p>" + TAIL
    assert ch1.startswith(HEAD)
    _, issues = scan_chapter(tmp_path / "s.epub", ch1)
    assert "bloodred" not in asked  # a compound of known words: no slow suggestion search for it
    assert "recieve" in asked and found(issues, "spelling", key="recieve")[0].replacement == "receive"


def test_letters_swapped_into_another_real_word_are_listed_unticked(tmp_path):
    from samples import make_toc_epub
    from sift.clean.spell import SpellBackend
    from sift.common.config import Config
    from sift.detect.scan import scan
    from sift.epub.book import EpubBook

    story = (
        "<p>He was a slave of the clan, and a slave never rests.</p><p>He was born a slave.</p>"
        "<p>He stayed calm. His calm voice was steady.</p><p>Her silver sword caught the light.</p>"
        "<p>We will meet later, and later the rain came.</p><p>The arms were tired. He kept a ram.</p>"
    ) * 25
    odd = (
        "<p>Everyone knew how he ended up a salve.</p>"  # Shadow Slave: a slip
        "<p>His clam voice echoed.</p>"  # The Author's POV: a slip
        "<p>The healer spread a healing salve on the cut.</p>"  # red herring: 'healing slave' is never said
        "<p>There was only a sliver of hope.</p>"  # red herring: 'a silver of' is never said
        "<p>He had an alter ego.</p>"  # red herring
        "<p>The rams were tired.</p>"  # red herring: the book says 'ram' too, so 'rams' is its word
    )
    book = EpubBook(make_toc_epub(tmp_path / "s.epub", [story, odd]))
    book.load("en")
    cfg = Config(lang="en")
    cfg.spell = SpellBackend.create(cfg)
    issues = scan(book, cfg)
    got = [(i.original, i.replacement, i.para.text) for i in found(issues, "swapped_letters")]
    assert sorted(got) == [
        ("clam", "calm", "His clam voice echoed."),
        ("salve", "slave", "Everyone knew how he ended up a salve."),
    ]
    assert not any(i.default for i in found(issues, "swapped_letters"))
    assert "“salve” 2× or “slave” 75×" in found(issues, "swapped_letters", "salve")[0].f.group


def test_name_with_two_letters_swapped(tmp_path):
    from samples import HEAD, TAIL, scan_chapter

    ch = (
        HEAD
        + "<p>They entered the Labyrinth.</p>" * 12
        + "<p>It was a labyrinth.</p>" * 12
        + "<p>You saw them in the Labirynth.</p>"  # the i and y, two letters apart
        + TAIL
    )
    _, issues = scan_chapter(tmp_path / "b.epub", ch)
    hits = found(issues, "spelling", key="labirynth")
    assert len(hits) == 1 and hits[0].replacement == "Labyrinth" and not hits[0].default
    assert "two letters swapped from “labyrinth” (used 24×)" in hits[0].f.message


@pytest.mark.parametrize("uses", [30, 2])
def test_swapped_letters_red_herrings(tmp_path, uses):
    from samples import HEAD, TAIL, scan_chapter

    ch = HEAD + "<p>Then old Mordane spoke to them.</p>" * 30 + "<p>Then old Modrane spoke to them.</p>" * uses + TAIL
    _, issues = scan_chapter(tmp_path / "b.epub", ch)
    hits = [
        i
        for check in ("spelling", "name_variant")
        for i in found(issues, check)
        if i.original in ("Mordane", "Modrane")
    ]
    if uses == 30:
        assert not hits  # two names used equally: nobody's typo
    assert not any(i.default for i in hits)


@pytest.mark.parametrize(
    "common, uses, rare",
    [
        ("Kamot", 25, "Tamok"),  # under 6 letters
        ("Masolek", 19, "Kasolem"),  # one use under the threshold
    ],
)
def test_swapped_letters_guards(tmp_path, common, uses, rare):
    from samples import HEAD, TAIL, scan_chapter

    ch = HEAD + f"<p>Then old {common} spoke to them.</p>" * uses + f"<p>Then old {rare} spoke to them.</p>" + TAIL
    _, issues = scan_chapter(tmp_path / "b.epub", ch)
    assert not found(issues, "spelling", key=rare.lower())


def test_run_together_words_are_suggested_as_two(tmp_path):
    from samples import HEAD, TAIL, scan_chapter

    ch = (
        HEAD
        + "<p>He raised his left hand, and she looked at them while the ride went on for him.</p>" * 4
        + "<p>Now it was to hisleft, so she looked atthem and glared at himfor a while.</p>"
        + "<p>It was the whitch that he had seen, and nothing else would come to mind.</p>"
        + TAIL
    )
    issues = scan_chapter(tmp_path / "t.epub", ch)[1]
    got = {i.original: i.replacement for i in issues if i.checker.id == "spelling"}
    assert got["hisleft"] == "his left"
    assert got["atthem"] == "at them"
    assert got["himfor"] == "him for"
    assert got.get("whitch") != "w hitch"  # a typo is not two words


def test_a_run_together_word_seen_often_is_still_listed(tmp_path):
    from samples import HEAD, TAIL, scan_chapter

    ch = (
        HEAD
        + "<p>She looked at them, and then she looked back at them.</p>" * 4
        + "<p>Now she looked atthem and waited.</p>" * 6
        + TAIL
    )
    issues = scan_chapter(tmp_path / "t.epub", ch)[1]
    assert {i.replacement for i in issues if i.original == "atthem"} == {"at them"}
