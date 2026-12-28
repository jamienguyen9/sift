"""Cases from the second round of real books (The Author's POV, Reverend Insanity), each with a red herring."""

from __future__ import annotations

import zipfile

import pytest

from samples import FINGERPRINT, HEAD, POV, TAIL, found, make_chapters_epub, make_epub, scan_chapter
from sift.clean.apply import apply_fixes
from sift.clean.markup import repair_markup
from sift.clean.spell import SpellBackend
from sift.common.config import Config
from sift.common.textutil import detection_view, span_back, visible_text
from sift.detect.scan import group_issues, scan
from sift.epub.book import EpubBook
from sift.epub.split import read_contents
from sift.epub.writer import write_epub
from sift.session import Scanned, pending_markup


def text_of(book, needle):
    para = next(p for p in book.paragraphs() if needle in p.text)
    return "".join(para.block.itertext())


def ticked(issues):
    return [i for i in issues if i.default and i.fixable]


@pytest.fixture()
def pov(tmp_path):
    book, issues = scan_chapter(tmp_path / "pov.epub", POV)
    return book, [i for i in issues if i.para.doc.href.endswith("ch1.xhtml")]


@pytest.fixture()
def fingerprint(tmp_path):
    book, issues = scan_chapter(tmp_path / "fp.epub", FINGERPRINT)
    return book, [i for i in issues if i.para.doc.href.endswith("ch1.xhtml")]


def test_lookalike_view_reads_disguised_site_names():
    for disguised in ("fгee\U0001d464ebɳoveɭ.cøm", "freēwēbnovel.com", "freewebnovel-cσ๓"):
        view, idx = detection_view(disguised)
        assert view.replace("-", ".") == "freewebnovel.com" and idx is None
    assert detection_view("plain text, nothing odd") == ("plain text, nothing odd", None)
    assert detection_view("café")[0] == "cafe"  # red herring: only the view changes, never the book


def test_disguised_watermarks_are_one_group_and_cut_whole(pov):
    book, issues = pov
    wm = found(issues, "watermark")
    keys = {i.f.group for i in wm}
    assert "freewebnovel.com (disguised with lookalike characters)" in keys
    assert len([i for i in wm if "freewebnovel" in i.f.group]) == 3
    assert not found(issues, "homoglyph")  # the pieces belong to the watermark, not a second finding
    apply_fixes(ticked(issues), book)
    assert text_of(book, "Type").strip() == "Type"
    assert text_of(book, "He nodded").strip() == "He nodded."
    assert text_of(book, "guard sighed").strip() == "The guard sighed."  # no '-cσ๓' left behind


def test_panda_novel_lead_ins_go_with_the_site(pov):
    book, issues = pov
    apply_fixes(ticked(issues), book)
    assert text_of(book, "her mouth") == "It reached her mouth."
    assert text_of(book, "incoming attack") == "The incoming attack. Channeling my mana, I struck."
    kept = ["".join(p.block.itertext()) for p in book.paragraphs() if p.block.getparent() is not None]
    assert not [t for t in kept if ("panda" in t and "panda novel for" not in t) or "Read More" in t]


def test_prose_and_real_urls_are_not_watermarks(pov):
    _, issues = pov
    for needle in ("come to novels", "find in novels", "Comments?", "search bar", "panda novel for", "word hung"):
        assert not [i for i in issues if needle in i.para.text and i.checker.id in ("watermark", "boilerplate")]
    assert not [i for i in found(issues, "watermark") if "://" in i.para.text]  # never half a URL


def test_source_and_community_links_go_whole(pov):
    book, issues = pov
    bp = {i.f.group: i for i in found(issues, "boilerplate")}
    source = bp["link to the site the book was saved from"]
    assert source.default and source.f.op == "remove_block" and "Table of Contents URL" in source.para.text
    bare = bp["paragraph that is only a web address"]
    assert not bare.default  # red herring: a modern story can print an address on its own line
    assert bp["community or donation link (Discord, Patreon…)"].default
    apply_fixes(ticked(issues), book)
    kept = ["".join(p.block.itertext()) for p in book.paragraphs() if p.block.getparent() is not None]
    assert not [t for t in kept if "Table of Contents" in t or "XkXX" in t]
    assert any("hero-guild.example.com/board" in t for t in kept)


def test_titled_site_names_and_punctuation_ads(pov):
    book, issues = pov
    apply_fixes(ticked(issues), book)
    assert text_of(book, "Kevin answered") == "Since he said that, Kevin answered."
    assert text_of(book, "suddenly asked") == "Snapping his head around, Kevin suddenly asked."
    assert text_of(book, "Wait") == "Wait…?"  # red herring: a real question mark after an ellipsis
    assert text_of(book, "enormous orc") == "It was an enormous orc. His presence drew every eye."


def test_site_link_in_a_block_that_cannot_go_loses_its_text(tmp_path):
    ch = HEAD + '<div id="info"><b>Table of Contents URL: </b>https://site.example.com/novel/x</div><p>Kept.</p>' + TAIL
    book, issues = scan_chapter(tmp_path / "s.epub", ch)
    link = found(issues, "boilerplate", key="link to the site")
    assert len(link) == 1 and link[0].default and link[0].f.op == "replace"
    apply_fixes(ticked(issues), book)
    root = next(d for d in book.docs if d.href.endswith("ch1.xhtml")).tree.getroot()
    assert "site.example" not in "".join(root.itertext()) and root.find(".//{*}div[@id='info']") is not None


def test_watermark_in_a_block_that_cannot_go_is_still_cut(tmp_path):
    ch = (
        HEAD + '<div id="article"><h1>Chapter 546</h1>\n<subtxt> fгeewёbnoѵel_cσm</subtxt><p> "Ugh."\n</p></div>' + TAIL
    )
    book, issues = scan_chapter(tmp_path / "a.epub", ch)
    wm = found(issues, "watermark")
    assert len(wm) == 1 and wm[0].default and wm[0].f.op == "replace"
    apply_fixes(ticked(issues), book)
    doc = next(d for d in book.docs if d.href.endswith("ch1.xhtml"))
    text = "".join(doc.tree.getroot().itertext())
    assert "cσm" not in text and "Ugh." in text and doc.tree.getroot().find(".//{*}div[@id='article']") is not None


def test_quote_space_after_leading_whitespace_is_one_fix(pov):
    book, issues = pov
    what = [i for i in issues if "What the" in i.para.text and i.checker.id == "quote_space"]
    assert [i.f.group for i in what] == ["space after the opening quote"] and what[0].default
    ahead = [i for i in issues if "Go ahead" in i.para.text and i.checker.id in ("quote_space", "quotes")]
    spaces = [i for i in ahead if i.f.group.startswith("space")]
    assert len(spaces) == 1  # not once from each check (the apply log said 'overlapping edit skipped')
    _, skipped = apply_fixes(ticked(issues), book)
    assert not [s for s in skipped if "overlapping" in s]


def test_opening_single_quote_at_paragraph_start_curls_open(pov):
    book, _ = pov
    from sift.checkers.typography import StraightQuotes

    para = next(p for p in book.paragraphs() if "What the" in p.text)
    first = next(f for f in StraightQuotes().conversions(para))
    assert first.replacement == "‘"


def test_a_fix_inside_a_repeated_title_does_not_keep_it(pov):
    book, issues = pov
    rep = found(issues, "repeated_heading")
    assert len(rep) == 1 and rep[0].default
    apply_fixes(ticked(issues), book)
    assert [p.text for p in book.paragraphs() if p.block.getparent() is not None and "Back" in p.text] == [
        "Chapter 3 - l\u2019m Back [2]"  # the h1 stays (fixed in the tree: I\u2019m), the h2 copy goes
    ]


def test_arrows_keep_their_hyphens(pov):
    _, issues = pov
    dashes = found(issues, "dashes")
    assert not [i for i in dashes if "Profession" in i.para.text]
    assert [i.replacement for i in dashes if "badly" in i.para.text] == ["\u2014"]  # red herring


def test_l_for_i_before_an_apostrophe(pov):
    _, issues = pov
    fixes = {(i.original, i.replacement) for i in found(issues, "ocr_l_i")}
    assert ("l'm", "I'm") in fixes and ("l’ve", "I’ve") in fixes
    assert not [i for i in found(issues, "ocr_l_i") if "homme" in i.original]  # French l' stays


def test_zero_width_characters_do_not_hide_fixes(fingerprint):
    book, issues = fingerprint
    assert found(issues, "repeat", key='"not not"')[0].default
    assert found(issues, "multi_space")
    assert found(issues, "space_after")
    assert found(issues, "heading_cleanup")
    apply_fixes(ticked(issues), book)
    assert text_of(book, "blessed") == "This blessed land did not have marks."
    assert text_of(book, "activate") == "He needed time to activate this move. Zhou warned him."
    assert text_of(book, "Wan") == "Chapter 2260 - Wan Gu Chou"


def test_repeats_that_are_right_are_left_alone(fingerprint):
    _, issues = fingerprint
    rep = found(issues, "repeat")

    def on(needle):
        return [i for i in rep if needle in i.para.text]

    assert not on("heaven") and not on("Your will") and not on("cave-in") and not on("This, this")
    assert on("A grade") and not on("A grade")[0].default
    assert on("cost her") and not on("cost her")[0].default
    assert {i.original for i in ticked(on("the gate"))} == {" the", " will"}  # red herrings: real typos


def test_rn_misreading_needs_a_lowercase_sighting(fingerprint):
    _, issues = fingerprint
    assert not [i for i in ticked(found(issues, "spelling")) if i.original == "Comy"]


@pytest.mark.parametrize("ch", [POV, FINGERPRINT])
def test_applying_the_defaults_leaves_nothing_ticked(tmp_path, ch):
    book, issues = scan_chapter(tmp_path / "b.epub", ch)
    apply_fixes(ticked(issues), book)
    write_epub(book, tmp_path / "out.epub")
    again = EpubBook(tmp_path / "out.epub")
    again.load("en")
    cfg = Config(lang="en")
    cfg.spell = SpellBackend.create(cfg)
    left = [(i.checker.id, i.f.group) for i in ticked(scan(again, cfg))]
    assert not left, left


def test_tags_that_are_not_html_are_taken_out(tmp_path):
    ch = HEAD + "<p>Type<subtxt> site.com</subtxt> more.</p><p>Plain <em>kept</em>.</p>" + TAIL
    book = EpubBook(make_epub(tmp_path / "t.epub", ch1=ch))
    book.load("en")
    fixes = repair_markup(book, apply=True)
    assert [f.detail for f in fixes if "isn't HTML" in f.kind] == ["<subtxt>"]
    doc = next(d for d in book.docs if d.href.endswith("ch1.xhtml"))
    root = doc.tree.getroot()
    assert not root.findall(".//{*}subtxt") and root.findall(".//{*}em")  # red herring: <em> stays
    assert "Type site.com more." in "".join(root.itertext())


def test_dialog_counts_only_problems_left_after_the_fixes(tmp_path):
    footer = '<div align="left">If you find any errors ( broken links, non-standard content, etc.. ), Please let us know &lt; report chapter &gt; so we can fix it as soon as possible.</div>'
    ch = HEAD + f'<p align="center">Kept and centred.</p>{footer}' + TAIL
    book, issues = scan_chapter(tmp_path / "f.epub", ch)
    fixes = repair_markup(book, apply=False)
    s = Scanned(book, None, issues, group_issues(issues), "x", markup_fixes=fixes)
    assert "×2" in pending_markup(s, set())
    assert "×1" in pending_markup(s, {i.id for i in ticked(issues)})  # the footer's align goes with it


def test_zero_width_titles_number_chapters_and_short_names(tmp_path):
    path = make_chapters_epub(tmp_path / "zw.epub", n=6)
    with zipfile.ZipFile(path) as zf:
        entries = {i.filename: zf.read(i) for i in zf.infolist()}
    for name in ("OEBPS/toc.ncx", "OEBPS/nav.xhtml"):
        entries[name] = entries[name].replace(b"Chapter 4:", "Chapter‌ ‌4:".encode())
    with zipfile.ZipFile(path, "w") as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    book = EpubBook(path)
    assert [c.number for c in read_contents(book).chapters] == [1, 2, 3, 4, 5, 6]
    book.load("en")
    assert any(d.short == "Ch. 4" for d in book.docs)


def test_visible_text_maps_back():
    text = "did‌ ‌not not"
    view, keep = visible_text(text)
    assert view == "did not not"
    assert span_back(keep, 7, 11, len(text)) == (9, 13) and text[9:13] == " not"
    assert visible_text("plain") == ("plain", None)


def test_a_failed_kepubify_is_reported(tmp_path, monkeypatch):
    from sift.epub import kepub

    fake = tmp_path / "kepubify"
    fake.write_text("#!/bin/sh\necho broken >&2\nexit 3\n")
    fake.chmod(0o755)
    monkeypatch.setattr(kepub.shutil, "which", lambda name: str(fake))
    book = EpubBook(make_epub(tmp_path / "k.epub"))
    book.load("en")
    how = kepub.make_kepub(book, tmp_path / "k.kepub.epub")
    assert how == ("built-in converter", "kepubify failed: broken")
    assert str(how) == "built-in converter (kepubify failed: broken)"  # how the change log names it


def test_new_ignore_words_start_on_their_own_line(tmp_path):
    from sift.session import ReviewResult, ScanOptions, save_review

    a = ScanOptions()
    a.ignore_words = str(tmp_path / "ignore.txt")
    (tmp_path / "ignore.txt").write_text("zarquon")  # edited by hand, no line break at the end
    s = Scanned(None, None, [], {}, "")
    save_review(s, ReviewResult(None, set(), {"glorbix"}), a)
    assert (tmp_path / "ignore.txt").read_text().split() == ["zarquon", "glorbix"]


def test_book_wide_quote_choice_says_whole_book(tmp_path):
    ch = HEAD + "".join(f'<p>"Hello," she said, "it\'s day {k}."</p>' for k in range(30)) + TAIL
    book, issues = scan_chapter(tmp_path / "q.epub", ch)
    group = next(g for gs in group_issues(issues).values() for g in gs if g.issues[0].f.op == "convert_quotes")
    assert group.stats(book) == "the whole book"
