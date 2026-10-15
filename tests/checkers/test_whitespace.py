"""Whitespace checks, including <br> and empty-paragraph edge cases."""

from __future__ import annotations

from samples import found


def test_whitespace_and_virtual_breaks(scanned):
    _, _, issues = scanned
    lead = found(issues, "leading_ws")
    assert any(i.para.text.startswith(" Hermione") and i.default for i in lead)
    verse = next(i for i in lead if "Indented verse" in i.para.text)
    assert not verse.default  # verse indentation is deliberate
    assert not any("line two" in i.para.text for i in issues if i.checker.id in ("leading_ws", "trailing_ws"))
    assert found(issues, "multi_space", key="after sentence")
    assert found(issues, "space_before", original=" ")


def test_empty_paragraphs(scanned):
    _, _, issues = scanned
    emp = found(issues, "empty_p")
    kinds = {i.f.group: i for i in emp}
    assert kinds["empty paragraph that is a link target (kept)"].fixable is False
    assert "empty <p>" in kinds and "spacer paragraph (likely a scene break)" in kinds
    assert not any(i.default for i in emp)


def test_split_paragraph_detected(scanned):
    _, _, issues = scanned
    sp = found(issues, "split_para")
    assert len(sp) == 1 and not sp[0].default
