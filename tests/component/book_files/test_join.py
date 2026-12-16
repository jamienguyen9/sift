"""Joining several parts of one story into one book: order, repeats at the seams, warnings, the package."""

from __future__ import annotations

import pytest

from samples import make_part_epub
from sift.epub.join import JoinError, plan_join


def test_parts_are_ordered_by_chapter_number(tmp_path):
    a = make_part_epub(tmp_path / "b.epub", 6, 10)
    b = make_part_epub(tmp_path / "a.epub", 1, 5)
    plan = plan_join([a, b])
    assert [p.path.name for p in plan.parts] == ["a.epub", "b.epub"]


def test_exact_repeats_at_the_seam_are_left_out(tmp_path):
    a = make_part_epub(tmp_path / "a.epub", 1, 5)
    b = make_part_epub(tmp_path / "b.epub", 4, 8)  # 4 and 5 again, same text
    plan = plan_join([a, b])
    assert [c.number for c in plan.parts[1].keep] == [6, 7, 8]
    assert plan.repeats == ["Chapter 4: Part 4", "Chapter 5: Part 5"]


def test_same_number_with_different_text_is_kept_and_warned(tmp_path):
    a = make_part_epub(tmp_path / "a.epub", 1, 5)
    b = make_part_epub(tmp_path / "b.epub", 5, 8, text={5: "<p>" + "Edited later. " * 60 + "</p>"})
    plan = plan_join([a, b])
    assert [c.number for c in plan.parts[1].keep] == [5, 6, 7, 8]
    assert any("Chapter 5" in w and "different text" in w for w in plan.warnings)


def test_red_herring_alike_titles_different_text_are_not_repeats(tmp_path):
    a = make_part_epub(tmp_path / "a.epub", 1, 3)
    b = make_part_epub(tmp_path / "b.epub", 4, 6)
    plan = plan_join([a, b])
    assert plan.repeats == [] and plan.warnings == []


def test_gap_between_parts_is_warned(tmp_path):
    plan = plan_join([make_part_epub(tmp_path / "a.epub", 1, 5), make_part_epub(tmp_path / "b.epub", 9, 12)])
    assert any("6-8" in w for w in plan.warnings)


def test_unnumbered_parts_keep_the_given_order_with_a_warning(tmp_path):
    a = make_part_epub(tmp_path / "z.epub", 1, 3, numbered=False)
    b = make_part_epub(tmp_path / "a.epub", 4, 6, numbered=False)
    plan = plan_join([a, b])
    assert [p.path.name for p in plan.parts] == ["z.epub", "a.epub"]
    assert any("order" in w for w in plan.warnings)


def test_title_comes_from_a_shared_series(tmp_path):
    a = make_part_epub(tmp_path / "a.epub", 1, 5, title="Long Road Vol. 1", series="Long Road", series_index="1")
    b = make_part_epub(tmp_path / "b.epub", 6, 9, title="Long Road Vol. 2", series="Long Road", series_index="2")
    assert plan_join([a, b]).title == "Long Road"
    c = make_part_epub(tmp_path / "c.epub", 10, 12, title="Other Title")
    assert plan_join([a, c]).title == "Long Road Vol. 1"  # no shared series: part 1's title


def test_different_authors_are_warned(tmp_path):
    a = make_part_epub(tmp_path / "a.epub", 1, 3)
    b = make_part_epub(tmp_path / "b.epub", 4, 6, author="Someone Else")
    assert any("author" in w.lower() for w in plan_join([a, b]).warnings)


def test_fewer_than_two_parts_is_refused(tmp_path):
    with pytest.raises(JoinError):
        plan_join([make_part_epub(tmp_path / "a.epub", 1, 5)])
