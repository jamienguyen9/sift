"""Words used for one another: laying for lying."""

from __future__ import annotations

from samples import HEAD, TAIL, found, scan_chapter


def test_laying_for_lying(tmp_path):
    ticked = [
        "A carcass was laying on the floor.",
        "Laying on the ground, he stared up.",
        "She was still laying there.",
        "They remained laying in ambush.",
    ]
    listed = ["He looked at the item laying on his palm.", "The hens were laying in the barn."]
    silent = [
        "They were laying explosive charges.",
        "He was laying down the law.",
        "Laying a hand on her arm, he spoke.",
        "They were laying waste to the city.",
        "She was laying on the charm.",
        "He was laying it on thick.",
        "We are laying in supplies.",
        "He was laying on a coat of paint.",
        "The healer was laying on hands.",
    ]
    body = "".join(f"<p>{t}</p>" for t in ticked + listed + silent)
    _, issues = scan_chapter(tmp_path / "b.epub", HEAD + body + TAIL)
    hits = {i.para.text: i for i in found(issues, "lay_lie")}
    assert set(hits) == set(ticked + listed)
    assert all(hits[t].default for t in ticked) and not any(hits[t].default for t in listed)
    assert hits[ticked[1]].f.replacement == "Lying"
