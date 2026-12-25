"""Words used for one another: laying for lying."""

from __future__ import annotations

from samples import HEAD, TAIL, found, scan_chapter


def test_laying_for_lying(tmp_path):
    ticked = [
        "A carcass was laying on the floor.",
        "Laying on the ground, he stared up.",
        "She was still laying there.",
        "They remained laying in ambush.",
        "He was laying in bed, awake.",
        "She was laying on her side and waited.",
        "The man was laying in a pool of blood.",
        "He was laying flat on his back.",
        "The beast was just laying there\u2026",
    ]
    listed = ["He looked at the item laying on his palm.", "The hens were laying in the barn."]
    listed += [
        "He was laying in the last brick.",
        "The workers were laying in the new floorboards.",
        "They were laying in a stock of firewood.",
        "He was laying on the pressure.",
        "He was laying on new taxes.",
        "The cook was laying on a feast.",
        "She was laying on the table a map.",
        "His task was laying dead branches over the pit.",
        "My job was laying flat stones.",
        "They were laying dead comrades on the cart.",
        "The masons were laying there a new road.",
        "She was laying on the ground a thick blanket.",
        "Laying on the floor a sheet, she began.",
        "He was laying on the ground rules.",
        "The chickens were laying there.",
        "The geese were laying in the reeds.",
        "A turtle was laying there.",
    ]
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
        "He was playing there.",
        "They were re-laying on the floor.",
    ]
    body = "".join(f"<p>{t}</p>" for t in ticked + listed + silent)
    _, issues = scan_chapter(tmp_path / "b.epub", HEAD + body + TAIL)
    hits = {i.para.text: i for i in found(issues, "lay_lie")}
    assert set(hits) == set(ticked + listed)
    assert all(hits[t].default for t in ticked) and not any(hits[t].default for t in listed)
    assert hits[ticked[1]].f.replacement == "Lying"
