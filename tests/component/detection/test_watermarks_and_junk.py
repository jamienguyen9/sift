"""Scraper junk: watermarks, lookalike letters, zero-width spam, site footers."""

from __future__ import annotations

import pytest

from samples import HEAD, TAIL, ZW, ZW_PARA, found, scan_chapter
from sift.clean.apply import apply_fixes
from sift.clean.spell import SpellBackend
from sift.common.config import Config
from sift.common.textutil import detection_view
from sift.detect.scan import scan
from sift.epub.book import EpubBook
from sift.epub.writer import write_epub
from sift.epub.xmlutil import local


def test_watermarks_removed_cleanly(web):
    _, _, issues = web
    wm = found(issues, "watermark")
    assert len(wm) == 4 and all(i.default for i in wm)
    mid = next(i for i in wm if "feet" in i.para.text)
    t = mid.para.text
    assert t[: mid.f.start] + t[mid.f.end :] == (
        "Sunny felt his feet leaving the ground. His voice was full of indignation."
    )
    end = next(i for i in wm if "implements" in i.para.text)
    assert end.para.text[: end.f.start] == "She was surrounded by notebooks and writing implements."
    exotic = next(i for i in wm if "Stone" in i.para.text)
    assert exotic.para.text[exotic.f.end :].startswith("The Stone Saint")
    assert not any("web novel" in i.para.text for i in wm)  # ordinary prose is left alone
    inside = {(i.para.index, i.checker.id) for i in issues if "lightnovel" in detection_view(i.original)[0]}
    assert inside <= {(i.para.index, "watermark") for i in wm}  # no duplicate spelling/homoglyph hits


def test_homoglyphs_and_guess(web):
    _, _, issues = web
    hg = found(issues, "homoglyph")
    cheeks = next(i for i in hg if i.replacement == "cheeks")
    assert cheeks.default and "с" in cheeks.original
    guess = next(i for i in hg if "stro" in i.original)
    assert guess.replacement == "stronger" and not guess.default


def test_zero_width_fingerprint_is_one_fix_per_paragraph(ri, tmp_path):
    book, _, issues = ri
    zw = found(issues, "zero_width")
    assert len(zw) == 3 and all(i.default and i.f.op == "strip_invisible" for i in zw)  # incl. spacer <p>
    assert not found(issues, "homoglyph")  # ’ in "Yuan’s" is not a foreign letter
    assert not [i for i in issues if i.para in [z.para for z in zw] and i.checker.id in ("stray", "spelling")]
    apply_fixes(zw)
    assert "".join(zw[0].para.block.itertext()) == ZW_PARA.replace(ZW, "")
    assert not any(ZW in "".join(i.para.block.itertext()) for i in zw)


def test_site_footer_comment_and_credits(ri):
    _, _, issues = ri
    bp = {i.f.group: i for i in found(issues, "boilerplate")}
    footer = next(i for k, i in bp.items() if k.startswith("site footer"))
    assert footer.f.op == "remove_block" and footer.default and local(footer.para.block.tag) == "div"
    assert bp["site button text: “COMMENT”"].default
    credit = bp["translator/editor credit line"]
    assert credit.f.op == "remove_block" and not credit.default  # credits are the translator's call
    inline = bp["translator/editor credit before the text"]
    assert inline.para.text[inline.f.end :].startswith("Dong Fang Yu Liang")
    footer_para = footer.para
    assert not [i for i in issues if i.para is footer_para and i is not footer]  # no noise inside it


@pytest.mark.parametrize(
    "snippet,left",
    [
        ("original limits", "The way surpassed its original limits."),
        ("Chu Du", "To think that Chu Du also came."),
        ("Mo Yao", "Mo Yao shouted again."),
        ("parched", "It poured on this parched land."),
        ("plain.", "He left the plain."),
        ("released", "Fang Yuan released them."),
        ("one move", "He won in one move."),
    ],
)
def test_phrase_watermarks_leave_no_debris(ri, snippet, left):
    _, _, issues = ri
    wm = [i for i in found(issues, "watermark") if snippet in i.para.text]
    assert len(wm) == 1
    t, i = wm[0].para.text, wm[0]
    assert (t[: i.f.start] + t[i.f.end :]).strip() == left


def test_watermark_only_paragraph_is_removed_and_urls_prose_kept(ri):
    _, _, issues = ri
    wm = found(issues, "watermark")
    whole = next(i for i in wm if i.para.text == "Read more chapter on NovelFull")
    assert whole.f.op == "remove_block"
    assert not any("https://" in i.para.text or "novelist" in i.para.text for i in wm)


def test_priority_overlap_lookup_finds_what_checking_every_span_finds():
    import random

    from sift.detect.scan import Spans

    rng = random.Random(7)
    spans = []
    for _ in range(300):  # short and long spans, empty ones, whole-paragraph removals
        s = rng.randrange(2000)
        spans.append((rng.randrange(1, 50), s, s + rng.choice([0, 1, 5, 40, 64, 65, 300, 2000]), "replace"))
    index = Spans(spans)
    for _ in range(3000):
        s = rng.randrange(2100)
        e = max(s + rng.choice([0, 1, 3, 100]), s + 1)
        hits = lambda found: {x for x in found if s <= x[2] and x[1] < e}  # noqa: E731 (scan's overlap test)
        assert hits(index.near(s, e)) == hits(spans)


PROMO = [  # (paragraph, what is left of it)
    ("Do you want to read more chapters?", ""),
    ("[Do you want to read more chapters ? ] Out there he waited.", "Out there he waited."),
    ("Sunny stared at him. Do you want to read more chapters?", "Sunny stared at him."),
    ('"Have you seen Sunny?" Do you want to read more chapters?', '"Have you seen Sunny?"'),
    ("Read First at meownovel.com", ""),
    ("Latest Update on meow novel.com", ""),
    ("me ow no vel.com is releasing your favorite novel", ""),
    ("You can read this novel at m eow no vel.com for better experience", ""),
    ("meow novel . com will be your favorite novel site", ""),
    ("Read only at m e o w n o v e l . c o m", ""),
    ("Please read this chapter at www.lightnovelreader.com for faster releases", ""),
    ("He left. \u201d Search Freewebnovel.com. on google\u201d.", "He left."),
    ("You can read the novel online free at LatestNovel.Net or NovelZone.Net", ""),
    ("This chapter upload first at NovelNext.com", ""),
    ("Thank you for reading this story at novelsemperor.com", ""),
    ("Visit our comic site Webnovel.live", ""),
    (
        "*** Can\u2019t wait until tomorrow to see more? Want to show your support? "
        "to read premium additional chapters ahead of time!",
        "",
    ),
    ("[T/N Note: To Get more Free chapters Quickly Support us on Patreon]", ""),
    (
        "For more and better novels updates. If you have any suggestions, "
        "please give it on the comment box or contact us on",
        "",
    ),
    (  # an ad with story after it: only the ad goes
        "To get more free chapters quickly support us on Patreon. Sunny opened his eyes and looked at the sky, "
        "then he stood up slowly and he screamed at it.",
        "Sunny opened his eyes and looked at the sky, then he stood up slowly and he screamed at it.",
    ),
    (
        "For more and better novels updates. Please contact us on Sunny woke up in the dark and stood.",
        "Sunny woke up in the dark and stood.",
    ),
    (
        "For more and better novels updates. Please contact us on discord.gg/abc Sunny woke up in the dark.",
        "Sunny woke up in the dark.",
    ),
    ("Latest Update on m e ow novel.com", ""),
    ("to read premium additional chapters ahead of time!", ""),
    (
        "He sat. Please read this chapter at www.lightnovelreader.com for faster releases. He stood.",
        "He sat. He stood.",
    ),
    ("Read First at meownovel.com. Sunny woke up.", "Sunny woke up."),
    ("Sunny woke up. Read First at meownovel.com. He sat.", "Sunny woke up. He sat."),
    ("He sat. Read First at meownovel.com. Latest Update on meownovel.com. He stood.", "He sat. He stood."),
    ("He ran. Read First at meownovel.com. This chapter upload first at NovelNext.com", "He ran."),
    ("He hid. Do you want to read more chapters? Do you want to read more chapters?", "He hid."),
    ("He swam. Do you want to read more chapters? Read only at meownovel.com", "He swam."),
    ("Do you want to read more chapters? Do you want to read more chapters?", ""),
    ("He woke.<br/>Do you want to read more chapters?", "He woke."),
    ("He rose. Do you want to read more chapters?<br/>", "He rose."),
    ('"What?!" Do you want to read more chapters ? ', '"What?!"'),
    ("Story here. Read First at meownovel.com \nLatest Update on meownovel.com", "Story here."),
]
KEPT = [
    '"Do you want to read more chapters?"',
    "\u2018Do you want to read more chapters?\u2019",
    '"Well. Do you want to read more chapters?"',
    "\u201cDo you want to read more chapters?\u201d she asked.",
    "Do you want to read more chapters of the grimoire, or shall we sleep?",
    "He could read the novel online, free of charge.",
    "Read only at night, he thought, as the cat gave a meow.",
    "Please read this chapter of the grimoire for faster releases of its seals.",
    '"Search freewebnovels on google," Effie said.',
    "You can read the novel online for free in the NovelZone archive.",
    "This chapter was the one to upload first.",
    '"Thank you for reading this story," said the novelsemperor.',
    '"Visit our comic site, it is webnovel.lively," Kai said.',
    '"Can\'t wait until tomorrow to see more?" Nephis asked about the premium additional chapters.',
    'Sunny opened the site. "Can\'t wait until tomorrow to see more?" it said. Sunny laughed and closed it. '
    "Then he paid to read premium additional chapters ahead of time.",
    "\u201cFor more and better novels updates,\u201d Kai read aloud, \u201cyou should contact us on Discord,\u201d "
    "and he laughed.",
    "He paid extra to read premium additional chapters ahead of time!",
    "He paid extra\nto read premium additional chapters ahead of time!",  # a source line wrap
    "Sunny wondered whether he should ask, so\ndo you want to read more chapters?",
    "He needed to get more free chapters quickly, and nobody would support us.",
    "She hoped for more and better novels updates from the library.",
]
_QUOTES = str.maketrans("\u201c\u201d\u2018\u2019", "\"\"''")  # default fixes may restyle quotes


def test_promo_lines_are_removed(tmp_path):
    lines = [line for line, _ in PROMO] + KEPT
    ch = HEAD + "".join(f"<p>{line}</p>" for line in lines) + TAIL
    book, issues = scan_chapter(tmp_path / "p.epub", ch)
    apply_fixes([i for i in issues if i.default and i.fixable], book)
    doc = next(d for d in book.docs if d.href.endswith("ch1.xhtml"))
    left = ["".join(el.itertext()) for el in doc.tree.iter("{*}p")]
    expected = [rest for _, rest in PROMO if rest] + KEPT
    assert [t.translate(_QUOTES) for t in left if t] == [t.translate(_QUOTES) for t in expected]
    write_epub(book, tmp_path / "out.epub")
    again = EpubBook(tmp_path / "out.epub")
    again.load("en")
    cfg = Config(lang="en")
    cfg.spell = SpellBackend.create(cfg)
    assert not [(i.checker.id, i.original) for i in scan(again, cfg) if i.default and i.fixable]
