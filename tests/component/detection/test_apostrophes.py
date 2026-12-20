"""Words with an apostrophe in an unusual place."""

from __future__ import annotations

from samples import found, scan_chapter


def hits(path, ch1):
    _, issues = scan_chapter(path, ch1)
    return found(issues, "odd_apostrophe")


def test_a_typed_for_possessive_s(tmp_path):
    got = hits(
        tmp_path / "b.epub",
        "<p>Cassia's sword was Cassia's pride. Ta's men held Ta's land.</p>"
        "<p>Previously, Cassia'a vision was clear.</p>"
        "<p>Then Cassia’a eyes closed on Effie'a spear.</p>"
        "<p>It was kind'a odd, y'a know.</p>" + "<p>Then Ta'a spoke.</p>" * 3,  # a name, whatever 'Ta's' says
    )
    assert sorted((i.f.group, i.default) for i in got) == [
        ("'Cassia'a' → 'Cassia's'", True),
        ("'Cassia’a' → 'Cassia’s'", True),
        ("'Effie'a' → 'Effie's'", False),  # no 'Effie's' to go by
    ]
    assert {(i.original, i.f.replacement) for i in got} == {("a", "s")}


def test_other_slips(tmp_path):
    got = hits(
        tmp_path / "b.epub",
        "<p>He w'as sure i'ts fine, and I would'v known. I'llbe there, I'tn said.</p>"
        "<p>The constellation 'Nail-Eating Rat'is delighted.</p>"
        "<p>I'Il go. The group'sinfluence grew.</p>"
        "<p>The legendary story'Demon King' replied.</p>",
    )
    ticked = sorted(i.f.group for i in got if i.default)
    assert ticked == [
        "'I'Il' → 'I'll'",
        "'I'llbe' → 'I'll be'",
        "'group'sinfluence' → 'group's influence'",
        "'i'ts' → 'it's'",
        "'would'v' → 'would've'",
    ]
    [v] = [i for i in got if "would" in i.f.group]
    assert (v.original, v.f.replacement) == ("v", "ve")  # stays inside the word
    assert sorted(i.f.group for i in got) == [
        "'I'Il' → 'I'll'",
        "'I'llbe' → 'I'll be'",
        "'I'tn'",
        "'Rat'is' → 'Rat' is'",
        "'group'sinfluence' → 'group's influence'",
        "'i'ts' → 'it's'",
        "'story'Demon' → 'story 'Demon'",
        "'w'as' → 'was'",
        "'would'v' → 'would've'",
    ]


def test_missing_space_after_a_possessive(tmp_path):
    got = hits(
        tmp_path / "b.epub",
        "<p>Zarvok's plan was Zarvok's aim.</p><p>It spread Zarvok'sinfluence and the group'sinfluence.</p>"
        "<p>He saw Quibbet'sforehead once.</p>",  # a name the book never writes with 's
    )
    assert sorted((i.f.group, i.default) for i in got) == [
        ("'Quibbet'sforehead' → 'Quibbet's forehead'", False),
        ("'Zarvok'sinfluence' → 'Zarvok's influence'", True),  # the book's own name
        ("'group'sinfluence' → 'group's influence'", True),  # a dictionary word
    ]


def test_normal_apostrophes_are_left_alone(tmp_path):
    assert not hits(
        tmp_path / "b.epub",
        "<p>Ma'am, it's five o'clock. O'Valley, N'Gai and d'Arc can't play hold'em; y'all C'mon.</p>"
        "<p>I would'v\u2014</p>"
        "<p>I'M SURE THEY'LL SAY YOU'RE RIGHT, the twins' cap'n said, rock'n'roll.</p>",
    )


def test_ignored_word(tmp_path):
    book, issues = scan_chapter(tmp_path / "b.epub", "<p>It was late.</p><p>Then Effie'a spear fell.</p>")
    [issue] = found(issues, "odd_apostrophe")
    assert issue.checker.ignore_word(issue.para, issue.f) == "Effie'a"
