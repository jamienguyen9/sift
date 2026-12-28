"""Proofreading fix lists: paragraph IDs, loading a list, sift text."""

from __future__ import annotations

import json
import re

import pytest

from samples import HEAD, TAIL, found, make_epub
from sift.clean.apply import apply_fixes
from sift.clean.fixlist import load_fixes, numbered
from sift.clean.issues import Op
from sift.clean.replay import para_hash
from sift.clean.rules import Rule
from sift.cli import main
from sift.common.config import Config
from sift.common.errors import EpubError
from sift.detect.scan import scan
from sift.epub.book import EpubBook
from sift.session import ScanOptions, apply_and_write, log_path, scan_book, write_log

ID = "3:0af21faab028"


def load(tmp_path, body):
    book = EpubBook(make_epub(tmp_path / "b.epub", ch1=HEAD + body + TAIL))
    book.load("en")
    return book


def write_list(tmp_path, *lines):
    path = tmp_path / "f.jsonl"
    path.write_bytes("\r\n".join(lines).encode())
    return path


def test_ids_are_numbered_hashes_of_body_paragraphs(tmp_path):
    book = load(tmp_path, "<p>One  two.</p><p> </p><p>One  two.</p>")
    rows = [(i, t) for i, p, t in numbered(book) if t == "One two."]
    (a, _), (b, _) = rows
    assert a != b and a.split(":")[1] == b.split(":")[1] == para_hash("One  two.")


def test_numbering_starts_at_one_and_skips_blank_paragraphs(tmp_path):
    book = load(tmp_path, "<p>\u00a0</p><p>\u200b</p><p> A<br/>b\u200b c. </p><p>D.</p>")
    rows = list(numbered(book))[:2]
    assert [(i.split(":")[0], t) for i, _, t in rows] == [("1", "A b c."), ("2", "D.")]


def test_load_fixes_counts_bad_lines_and_keeps_the_rest(tmp_path):
    good = '{"id": "3:0af21faab028", "find": "a", "replace": "b", "sure": true}'
    lines = [
        "\ufeff" + good,
        "",
        "[1]",
        "not json",
        '{"id": "x", "find": "a", "replace": "b"}',
        '{"id": "3:0af21faab028", "find": 5, "replace": "b"}',
        good,
        '{"id": "4:0af21faab028", "kind": "join"}',
    ]
    path = write_list(tmp_path, *lines)
    fixes = load_fixes(path)
    assert [(e.op, e.sure) for e in fixes.entries] == [("replace", True), ("join", False)]
    assert len(fixes.problems) == 4
    assert [p.split(":")[0] for p in fixes.problems] == ["line 3", "line 4", "line 5", "line 6"]
    with pytest.raises(EpubError):
        load_fixes(tmp_path / "missing.jsonl")


@pytest.mark.parametrize(
    "fields",
    [
        {"find": "", "replace": "b"},
        {"find": "a"},
        {"find": "a", "replace": None},
        {"find": "a", "replace": "b", "kind": 3},
        {"find": "a", "replace": "\ud800"},
        {"kind": "Join"},
    ],
)
def test_a_line_with_a_bad_field_is_a_problem(tmp_path, fields):
    fixes = load_fixes(write_list(tmp_path, json.dumps({"id": ID, **fields})))
    assert fixes.entries == [] and fixes.problems[0].startswith("line 1: ")


def test_entry_fields_and_defaults(tmp_path):
    lines = [
        json.dumps({"id": ID, "find": "a\u2028b", "replace": "", "sure": "yes"}, ensure_ascii=False),
        json.dumps({"id": ID, "kind": "remove", "sure": True}),
        json.dumps({"id": ID, "find": "a", "replace": "b", "kind": "join" + "x" * 60}),
    ]
    fixes = load_fixes(write_list(tmp_path, *lines))
    text, gone, long = fixes.entries
    assert (text.line, text.number, text.hash, text.kind, text.sure) == (1, 3, "0af21faab028", "fix", False)
    assert (text.find, text.replace) == ("a\u2028b", "")
    assert (gone.op, gone.sure, gone.find, gone.replace) == ("remove", True, "", "")
    assert long.op == "replace" and len(long.kind) == 40
    assert fixes.problems == []


def test_digest_follows_the_file(tmp_path):
    one = load_fixes(write_list(tmp_path, json.dumps({"id": ID, "kind": "join"}))).digest
    two = load_fixes(write_list(tmp_path, json.dumps({"id": ID, "kind": "remove"}))).digest
    assert one and one != two


def test_a_list_that_is_not_utf8_cannot_be_read(tmp_path):
    path = tmp_path / "f.jsonl"
    path.write_bytes(b'{"find": "caf\xe9"}')
    with pytest.raises(EpubError):
        load_fixes(path)


def test_sift_text_prints_id_tab_text(tmp_path, capsys):
    path = make_epub(tmp_path / "b.epub")
    assert main(["text", str(path)]) == 0
    first = capsys.readouterr().out.splitlines()[0]
    assert re.fullmatch(r"1:[0-9a-f]{12}\t.+", first)


def test_sift_text_prints_brackets_as_they_are(tmp_path, capsys):
    path = make_epub(tmp_path / "b.epub", ch1=HEAD + "<p>[bold] You gained [Memory].</p>" + TAIL)
    assert main(["text", str(path)]) == 0
    assert "\t[bold] You gained [Memory].\n" in capsys.readouterr().out


def test_sift_text_says_which_chapter_it_left_out(tmp_path, capsys):
    deep = HEAD + "<div>" * 2000 + "Lost." + "</div>" * 2000 + TAIL
    path = make_epub(tmp_path / "b.epub", ch1=deep)
    assert main(["text", str(path)]) == 0
    out, err = capsys.readouterr()
    assert "ch1.xhtml" in err and "skipped" in err
    assert out and "skipped" not in out


def test_sift_text_needs_a_book(tmp_path, capsys):
    assert main(["text", str(tmp_path / "no.epub")]) == 2
    bad = tmp_path / "bad.epub"
    bad.write_bytes(b"not a zip")
    assert main(["text", str(bad)]) == 1
    assert capsys.readouterr().out == ""


def ids(tmp_path, body):
    """The IDs of the first chapter's paragraphs, by shown text."""
    return {shown: ident for ident, _, shown in numbered(load(tmp_path, body))}


def scan_with(tmp_path, body, entries):
    book = load(tmp_path, body)
    lst = write_list(tmp_path, *(json.dumps(e) for e in entries))
    cfg = Config(lang="en", fixes=load_fixes(lst))
    return book, cfg, scan(book, cfg)


def fix(ident, find, replace, sure=True, kind="wrong word"):
    return {"id": ident, "find": find, "replace": replace, "sure": sure, "kind": kind}


def chapter_text(book):
    body = book.docs[0].tree.getroot().find(".//{*}body")
    return " ".join("".join(body.itertext()).split())


def test_sure_fixes_are_ticked_and_apply(tmp_path):
    body = "<p>The warrior casts ruled.</p>"
    entry = fix(ids(tmp_path, body)["The warrior casts ruled."], "casts ruled", "castes ruled")
    book, _, issues = scan_with(tmp_path, body, [entry])
    (hit,) = found(issues, "proofread")
    assert hit.default and (hit.original, hit.f.replacement) == ("casts", "castes")
    assert hit.f.group == "wrong word" and hit.checker.section == "Proofreading"
    apply_fixes([hit])
    assert "The warrior castes ruled." in chapter_text(book)


def test_offsets_map_back_past_extra_spaces_and_zero_width_characters(tmp_path):
    body = "<p>  The   warrior\u200b  <em>ca\u200bsts</em> ruled.</p>"
    entry = fix(ids(tmp_path, body)["The warrior casts ruled."], "warrior casts ruled.", "warrior castes ruled.")
    book, _, issues = scan_with(tmp_path, body, [entry])
    (hit,) = found(issues, "proofread")
    assert (hit.original, hit.f.replacement) == ("ca\u200bsts", "castes")
    apply_fixes([hit])
    assert "<em" not in chapter_text(book) and "castes ruled." in chapter_text(book)


@pytest.mark.parametrize(
    "find, new, after",
    [
        ("saw cat", "saw the cat", "I saw the cat today."),
        ("saw cat today.", "cat today.", "I cat today."),
    ],
)
def test_added_and_dropped_words(tmp_path, find, new, after):
    body = "<p>I saw cat today.</p>"
    book, _, issues = scan_with(tmp_path, body, [fix(ids(tmp_path, body)["I saw cat today."], find, new)])
    apply_fixes(found(issues, "proofread"))
    assert after in chapter_text(book)


def test_unsure_entry_never_displaces_a_ticked_fix(tmp_path):
    body = "<p>He waited... Then he left.</p>"
    entry = fix(ids(tmp_path, body)["He waited... Then he left."], "waited... Then", "waited. Then", sure=False)
    _, _, issues = scan_with(tmp_path, body, [entry])
    assert found(issues, "ellipsis")[0].default and not found(issues, "proofread_unsure")[0].default


def test_unmatched_and_ambiguous_entries_are_reported(tmp_path):
    body = "<p>The cat saw the dog.</p>"
    ident = ids(tmp_path, body)["The cat saw the dog."]
    entries = [fix(ident, "horse", "pony"), fix(ident, "he", "she"), fix("1:000000000000", "cat", "rat")]
    _, cfg, issues = scan_with(tmp_path, body, entries)
    assert not found(issues, "proofread") and "3 fix list entries not used" in cfg.warnings[-1]
    assert "line 1: " in cfg.warnings[-1] and len(cfg.warnings) == 1


def test_a_span_over_a_line_break_or_changing_nothing_is_reported(tmp_path):
    body = "<p>Story line.<br/>Ad line.</p>"
    ident = ids(tmp_path, body)["Story line. Ad line."]
    entries = [fix(ident, "line. Ad", "line, ad"), fix(ident, "Story", "Story")]
    _, cfg, issues = scan_with(tmp_path, body, entries)
    assert not found(issues, "proofread") and "2 fix list entries not used" in cfg.warnings[-1]


def test_moved_paragraph_is_found_by_its_hash(tmp_path):
    body = "<p>The warrior casts ruled.</p>"
    ident = ids(tmp_path, body)["The warrior casts ruled."]
    _, _, issues = scan_with(tmp_path, body, [fix("999:" + ident.split(":")[1], "casts", "castes")])
    assert len(found(issues, "proofread")) == 1


def test_a_hash_shared_by_two_paragraphs_needs_the_right_number(tmp_path):
    body = "<p>Same casts.</p><p>Same casts.</p>"
    ident = ids(tmp_path, body)["Same casts."]
    _, cfg, issues = scan_with(tmp_path, body, [fix("999:" + ident.split(":")[1], "casts", "castes")])
    assert not found(issues, "proofread") and "1 fix list entry not used" in cfg.warnings[-1]


def test_remove_and_join_entries(tmp_path):
    body = "<p>Read more here.</p><p>The warrior</p><p>ruled.</p>"
    known = ids(tmp_path, body)
    entries = [
        {"id": known["Read more here."], "kind": "remove", "sure": True},
        {"id": known["The warrior"], "kind": "join", "sure": True},
    ]
    book, _, issues = scan_with(tmp_path, body, entries)
    assert [i.f.op for i in found(issues, "proofread")] == [Op.REMOVE_BLOCK, Op.MERGE_NEXT]
    apply_fixes(found(issues, "proofread"))
    assert "Read more" not in chapter_text(book) and "The warrior ruled." in chapter_text(book)


def test_joining_the_last_paragraph_is_only_a_note(tmp_path):
    book = load(tmp_path, "<p>End</p>")
    ident = [i for i, p, _ in numbered(book) if p.doc is book.docs[0]][-1]
    _, _, issues = scan_with(tmp_path, "<p>End</p>", [{"id": ident, "kind": "join", "sure": True}])
    (hit,) = found(issues, "proofread")
    assert hit.f.op == Op.NOTE and not hit.ticked and hit.snippet()


def test_remove_is_only_a_note_when_the_block_holds_more(tmp_path):
    body = "<p>Story line.<br/>Ad line.</p>Loose text."
    known = ids(tmp_path, body)
    entries = [{"id": i, "kind": "remove", "sure": True} for t, i in known.items() if "line" in t or "Loose" in t]
    assert len(entries) == 2
    book, _, issues = scan_with(tmp_path, body, entries)
    before = chapter_text(book)
    hits = found(issues, "proofread")
    assert [i.f.op for i in hits] == [Op.NOTE, Op.NOTE]
    apply_fixes(hits)
    assert chapter_text(book) == before


def test_control_characters_never_reach_the_label(tmp_path):
    body = "<p>The warrior casts ruled.</p>"
    ident = ids(tmp_path, body)["The warrior casts ruled."]
    _, _, issues = scan_with(tmp_path, body, [fix(ident, "casts", "castes", kind="\x1b[31mred\x07")])
    (hit,) = found(issues, "proofread")
    assert hit.f.group == "[31mred"


@pytest.mark.parametrize(
    "new", ["too\nand", "a\tb", "a\x00", "a\x1b", "a\ue000", "a\ufffc", "a\ud800", "a\ufffe", "a\uffff"]
)
def test_a_replace_with_unprintable_characters_is_rejected(tmp_path, new):
    fixes = load_fixes(write_list(tmp_path, json.dumps(fix(ID, "two", new))))
    assert fixes.entries == [] and fixes.problems[0].startswith("line 1: ")


@pytest.mark.parametrize("blank", ["<p>&#160;</p>", "<p> </p>", "<p>\u200b</p>", '<p><img src="a.png" alt=""/></p>'])
def test_joining_a_blank_paragraph_is_only_a_note(tmp_path, blank):
    body = f"<p>The warrior</p>{blank}<p>ruled.</p>"
    entry = {"id": ids(tmp_path, body)["The warrior"], "kind": "join", "sure": True}
    book, _, issues = scan_with(tmp_path, body, [entry])
    (hit,) = found(issues, "proofread")
    assert hit.f.op == Op.NOTE and not hit.ticked
    before = chapter_text(book)
    apply_fixes([hit])
    assert chapter_text(book) == before


@pytest.mark.parametrize(
    "text, find, new",
    [
        ("He said l'm casts.", "said l'm casts", "says I'm cast"),
        ("Read latest chapters at freewebnovel.com casts", "casts", "castes"),
    ],
)
def test_an_unsure_entry_is_never_dropped_for_overlapping(tmp_path, text, find, new):
    body = f"<p>{text}</p>"
    _, cfg, issues = scan_with(tmp_path, body, [fix(ids(tmp_path, body)[text], find, new, sure=False)])
    assert len(found(issues, "proofread_unsure")) == 1 and not cfg.warnings


@pytest.mark.parametrize("ticked", [False, True])
def test_only_a_ticked_stronger_fix_displaces_a_sure_entry_and_it_is_reported(tmp_path, ticked):
    body = "<p>The warrior casts ruled.</p>"
    entry = fix(ids(tmp_path, body)["The warrior casts ruled."], "casts", "castes")
    book = load(tmp_path, body)
    cfg = Config(
        lang="en",
        fixes=load_fixes(write_list(tmp_path, json.dumps(entry))),
        rules=[Rule("casks", "casts", "casks", selected=ticked)],
    )
    issues = scan(book, cfg)
    assert len(found(issues, "proofread")) == (0 if ticked else 1)
    assert len(found(issues, "user_rule")) == 1
    assert cfg.warnings == (["1 fix list entry not used: line 1: overlapped by another fix"] if ticked else [])


def test_a_saved_scan_keeps_the_fixes_and_the_warning(tmp_path):
    body = "<p>The warrior casts ruled.</p>"
    ident = ids(tmp_path, body)["The warrior casts ruled."]
    lst = write_list(tmp_path, json.dumps(fix(ident, "casts", "castes")), "not json")
    opts = ScanOptions(fixes=str(lst))
    for cached in (False, True):
        s = scan_book(tmp_path / "b.epub", opts)
        notes = [n.text for n in s.notes]
        assert any("saved scan" in n for n in notes) == cached
        assert any("1 fix list entry not used: line 2: not JSON" in n for n in notes)
        assert [i.f.replacement for i in found(s.issues, "proofread")] == ["castes"]
    write_list(tmp_path, json.dumps(fix(ident, "casts", "castles")))  # a changed list is scanned again
    s = scan_book(tmp_path / "b.epub", opts)
    assert [i.f.replacement for i in found(s.issues, "proofread")] == ["castles"]


def test_auto_clean_with_fixes_writes_them(tmp_path):
    body = "<p>The warrior casts ruled.</p>"
    ident = ids(tmp_path, body)["The warrior casts ruled."]
    lst = write_list(tmp_path, json.dumps(fix(ident, "casts", "castes")))
    book, out = tmp_path / "b.epub", tmp_path / "out.epub"
    assert main(["clean", "--auto", str(book), "--fixes", str(lst), "-o", str(out)]) == 0
    cleaned = EpubBook(out)
    cleaned.load("en")
    assert "castes" in chapter_text(cleaned)


def test_report_shows_the_proofreading_section(tmp_path, capsys):
    body = "<p>The warrior casts ruled.</p>"
    ident = ids(tmp_path, body)["The warrior casts ruled."]
    lst = write_list(tmp_path, json.dumps(fix(ident, "casts", "castes")))
    assert main(["report", str(tmp_path / "b.epub"), "--fixes", str(lst)]) == 0
    assert "== Proofreading ==" in capsys.readouterr().out


def test_fixes_usage_errors(tmp_path, capsys):
    book, lst = str(make_epub(tmp_path / "b.epub")), str(write_list(tmp_path, ""))
    assert main(["clean", "--auto", book, book, "--fixes", lst]) == 2
    assert "--fixes takes one book." in capsys.readouterr().err
    for command in (["report", book], ["clean", "--auto", book]):
        assert main([*command, "--fixes", str(tmp_path / "no.jsonl")]) == 2
        assert "File not found" in capsys.readouterr().err


def joins(tmp_path, body, *starts, sure=True):
    known = ids(tmp_path, body)
    return scan_with(tmp_path, body, [{"id": known[s], "kind": "join", "sure": sure} for s in starts])


@pytest.mark.parametrize("between", ["<!--sse-->", "<!--sse--> \n<?pi x?>\n"])
def test_join_across_a_comment(tmp_path, between):
    body = f"<p>He looked at the sergeant and</p>{between}<p>said:</p>"
    book, _, issues = joins(tmp_path, body, "He looked at the sergeant and")
    done, skipped = apply_fixes(found(issues, "proofread"))
    assert done and not skipped
    assert "He looked at the sergeant and said:" in chapter_text(book)


def test_chained_joins_fold_into_one(tmp_path):
    body = "<p>one</p><!--a--><p>two</p><!--b--><p>three.</p>"
    book, _, issues = joins(tmp_path, body, "one", "two")
    apply_fixes(found(issues, "proofread"))
    assert "one two three." in chapter_text(book)


@pytest.mark.parametrize(
    "body",
    [
        "<div>The warrior</div><div>ruled.</div>",
        "<p>The warrior</p><h2>ruled.</h2>",
        "<p>The warrior</p><hr/><p>ruled.</p>",
        "<p>The warrior</p><!--c-->loose<p>ruled.</p>",
        "<p>The warrior</p>loose<!--c--><p>ruled.</p>",
    ],
)
def test_a_join_that_cannot_be_applied_is_only_a_note(tmp_path, body):
    book, _, issues = joins(tmp_path, body, "The warrior")
    (hit,) = found(issues, "proofread")
    assert hit.f.op == Op.NOTE and not hit.ticked
    before = chapter_text(book)
    apply_fixes([hit])
    assert chapter_text(book) == before


@pytest.mark.parametrize("sure", [True, False])
@pytest.mark.parametrize("end", ["market.", "market and bought a loaf of fresh bread for supper."])
def test_listed_join_and_split_para_join_once(tmp_path, sure, end):
    first = "He walked slowly down the long road to the"
    body = f"<p>{first}</p><p>{end}</p>"
    _, cfg, issues = joins(tmp_path, body, first, sure=sure)
    (hit,) = [i for i in issues if i.f.op == Op.MERGE_NEXT]
    ticked_split = end == "market."  # split_para ticks a short tail
    assert hit.ticked == (sure or ticked_split)
    assert hit.checker.id == ("proofread" if sure else "split_para" if ticked_split else "proofread_unsure")
    assert not cfg.warnings


NOTE_TEXT = "A pun on the word bridge."


@pytest.mark.parametrize(
    "rest, starts",
    [
        (f"<p>He said nothing at all. (T/N: {NOTE_TEXT})</p>", 1),
        (f"<p>(T/N: {NOTE_TEXT})</p>", 1),
        (f"<p>He said</p><p>nothing at all. (T/N: {NOTE_TEXT})</p>", 2),  # a chain of joins
    ],
)
def test_a_translator_note_survives_its_paragraph_being_joined(tmp_path, rest, starts):
    body = f"<p>The warrior turned and</p>{rest}"
    book, _, issues = joins(tmp_path, body, *["The warrior turned and", "He said"][:starts])
    picked = [i for i in issues if i.ticked]
    assert {Op.MERGE_NEXT, Op.FOOTNOTE} <= {i.f.op for i in picked}
    _, skipped = apply_fixes(picked)
    text = chapter_text(book)
    assert not skipped and "\ue000" not in text and "(T/N" not in text
    assert f"1. {NOTE_TEXT}" in text and "The warrior turned and" in text
    assert book.docs[0].tree.getroot().find(".//{*}p//{*}sup/{*}a") is not None


def test_a_translator_note_survives_a_picked_split_para_join(tmp_path):
    body = f"<p>He walked slowly down the long road to the</p><p>market and bought bread. (T/N: {NOTE_TEXT})</p>"
    book = load(tmp_path, body)
    issues = scan(book, Config(lang="en"))
    picked = [i for i in issues if i.ticked or i.f.op == Op.MERGE_NEXT]
    assert {Op.MERGE_NEXT, Op.FOOTNOTE} <= {i.f.op for i in picked}
    apply_fixes(picked)
    assert "\ue000" not in chapter_text(book) and f"1. {NOTE_TEXT}" in chapter_text(book)


@pytest.mark.parametrize("between, after", [("loose", ""), ("", "loose")])
def test_split_para_never_offers_a_join_apply_refuses(tmp_path, between, after):
    first = "He walked slowly down the long road to the"
    body = f"<p>He stopped there.</p><p>{first}</p>{between}<p>market.</p>{after}"
    issues = scan(load(tmp_path, body), Config(lang="en"))
    assert not found(issues, "split_para")


KEEP = "KEEP this story text."
TITLED = "<h1>Chapter 12</h1><p><b>C12: The long and winding road to the</b></p>"


def assert_join_refused(book, picked, op, keep=KEEP):
    """Apply in both orders of picking: the removal happens, the join is skipped, the text survives."""
    assert {op, Op.MERGE_NEXT} <= {i.f.op for i in picked}
    for order in (picked, picked[::-1]):
        fresh = EpubBook(book.path)
        fresh.load("en")
        same = {d.href: d.paragraphs for d in fresh.docs}
        for i in order:
            i.para = same[i.para.doc.href][i.para.index]
        done, skipped = apply_fixes(order)
        assert keep in chapter_text(fresh)
        assert op in {i.f.op for i in done}
        assert [s for s in skipped if "could not merge_next" in s]


@pytest.mark.parametrize(
    "body, starts",
    [
        (f"{TITLED}<p>{KEEP}</p>", ["C12: The long and winding road to the"]),
        (f"<h1>Chapter 12</h1><p><b>C12: Dawn</b></p><p>{KEEP}</p>", ["C12: Dawn"]),
        (f"<h1>Chapter 12</h1><h2>C12: Dawn</h2><p>{KEEP}</p>", ["C12: Dawn"]),
        (f"<h1>Chapter 12</h1><p><b>C12: Dawn</b></p><p>{KEEP}</p>", ["Chapter 12"]),  # into the heading
    ],
)
def test_a_join_on_a_taken_title_line_is_refused(tmp_path, body, starts):
    book, _, issues = joins(tmp_path, body, *starts)
    assert_join_refused(book, [i for i in issues if i.ticked], Op.RETITLE)


def test_default_picks_title_line_and_split_para_keep_the_next_paragraph(tmp_path):
    book = load(tmp_path, f"{TITLED}<p>keepme.</p>")
    issues = scan(book, Config(lang="en"))
    assert_join_refused(book, [i for i in issues if i.ticked], Op.RETITLE, "keepme.")


@pytest.mark.parametrize(
    "body, start",
    [
        (f"<p>Read more at novelfull.com</p><p>{KEEP}</p>", "Read more at novelfull.com"),
        (f"<h1>Chapter 1: Dawn</h1><p>Chapter 1: Dawn</p><p>{KEEP}</p>", "Chapter 1: Dawn"),
    ],
)
def test_a_join_on_a_removed_paragraph_is_refused(tmp_path, body, start):
    known = [(i, s) for i, _, s in numbered(load(tmp_path, body)) if s == start]
    book, _, issues = scan_with(tmp_path, body, [{"id": known[-1][0], "kind": "join", "sure": True}])
    assert_join_refused(book, [i for i in issues if i.ticked], Op.REMOVE_BLOCK)


def test_a_picked_split_para_join_into_a_repeated_heading_is_refused(tmp_path):
    body = f"<h1>The long road to the faraway city!</h1><p>The long road to the faraway city</p><p>and {KEEP}</p>"
    book = load(tmp_path, body)
    issues = scan(book, Config(lang="en"))
    picked = [i for i in issues if i.ticked or i.f.op == Op.MERGE_NEXT]
    assert_join_refused(book, picked, Op.REMOVE_BLOCK)


def test_a_listed_join_and_remove_on_one_paragraph(tmp_path):
    body = f"<p>Drop this line</p><p>{KEEP}</p>"
    ident = ids(tmp_path, body)["Drop this line"]
    entries = [{"id": ident, "kind": k, "sure": True} for k in ("join", "remove")]
    book, _, issues = scan_with(tmp_path, body, entries)
    assert_join_refused(book, [i for i in issues if i.ticked], Op.REMOVE_BLOCK)


@pytest.mark.parametrize(
    "body, text, why",
    [
        ('<p id="x">Read more here.</p>', "Read more here.", "it may be a link target"),
        ('<p><a id="x"></a>Read more here.</p>', "Read more here.", "it may be a link target"),
        ("<p>Read more<br/>here.</p>", "Read more here.", "it holds more than this line"),
        ('<p>Read more <img src="a.png" alt=""/>here.</p>', "Read more here.", "it holds more than this line"),
        ("Loose text.<p>Story.</p>", "Loose text.", "it holds more than this line"),
        (
            '<p id="x">Read more<br/>here.</p>',
            "Read more here.",
            "it holds more than this line and it may be a link target",
        ),
    ],
)
def test_a_remove_by_hand_says_the_true_reason(tmp_path, body, text, why):
    ident = next(i for t, i in ids(tmp_path, body).items() if t.replace("\ufffc", "") == text)
    _, cfg, issues = scan_with(tmp_path, body, [{"id": ident, "kind": "remove", "sure": True}])
    (hit,) = found(issues, "proofread")
    assert hit.f.op == Op.NOTE and hit.f.message == f"Proofreading: remove this paragraph by hand ({why})"
    assert cfg.warnings == [f"1 fix list entry left to do by hand: line 1: remove this paragraph by hand ({why})"]


def test_only_sure_entries_are_reported_as_left_to_do_by_hand(tmp_path):
    body = '<p id="x">Read more here.</p><p>The warrior</p><h2>ruled.</h2>'
    known = ids(tmp_path, body)
    remove, join = ({"id": known[t], "kind": k} for t, k in (("Read more here.", "remove"), ("The warrior", "join")))
    _, cfg, issues = scan_with(tmp_path, body, [remove, join | {"sure": True}, fix("9:000000000000", "a", "b")])
    assert len(found(issues, "proofread")) == len(found(issues, "proofread_unsure")) == 1
    assert [w.split(": ")[:2] for w in cfg.warnings] == [
        ["1 fix list entry not used", "line 3"],
        ["1 fix list entry left to do by hand", "line 2"],
    ]


def test_auto_clean_counts_what_it_skipped_and_what_is_left_by_hand(tmp_path, capsys):
    body = f'<p>Drop this line</p><p>{KEEP}</p><p id="x">Read more here.</p>'
    known = ids(tmp_path, body)
    entries = [{"id": known["Drop this line"], "kind": k, "sure": True} for k in ("join", "remove")]
    entries.append({"id": known["Read more here."], "kind": "remove", "sure": True})
    lst = write_list(tmp_path, *map(json.dumps, entries))
    argv = ["clean", "--auto", str(tmp_path / "b.epub"), "--fixes", str(lst), "-o", str(tmp_path / "out.epub")]
    assert main(argv) == 0
    out, err = capsys.readouterr()
    log = json.loads((tmp_path / "changes" / "out.epub.changes.json").read_text("utf-8"))
    assert len(log["skipped"]) == 1  # the join: its paragraph was removed
    assert out.splitlines()[-1].startswith("Applied 1 fix") and ", skipped 1. Wrote" in out
    assert "1 fix list entry left to do by hand: line 3: " in err


CASTS = "The warrior casts ruled."


def clean_then_update(tmp_path, first, second, custom=None, pick=True, drop=()):
    """Clean with the list entry first, then scan the newer download with second. Returns that scan."""
    body = f"<p>{CASTS}</p>"
    ident = ids(tmp_path, body)[CASTS]
    lst = write_list(tmp_path, json.dumps(fix(ident, "casts", **first)))
    s = scan_book(tmp_path / "b.epub", ScanOptions(fixes=str(lst)))
    (hit,) = [i for i in s.issues if i.checker.id.startswith("proofread")]
    hit.custom = custom
    picked = {i.id for i in s.issues if i.ticked} - {hit.id} | ({hit.id} if pick else set())
    out = tmp_path / "one.epub"
    log = log_path(out)
    write_log(log, apply_and_write(s, (picked, "epub", False), out))
    log.write_text(json.dumps({k: v for k, v in json.loads(log.read_text("utf-8")).items() if k not in drop}), "utf-8")
    new = make_epub(tmp_path / "new.epub", ch1=HEAD + body + "<p>A new line.</p>" + TAIL)
    write_list(tmp_path, json.dumps(fix(ident, "casts", **second)))
    return scan_book(new, ScanOptions(fixes=str(lst), update=str(out)))


@pytest.mark.parametrize("was_sure", [True, False])
@pytest.mark.parametrize("sure", [True, False])
def test_update_takes_the_corrected_list_over_the_last_one(tmp_path, was_sure, sure):
    s = clean_then_update(tmp_path, {"replace": "castles", "sure": was_sure}, {"replace": "castes", "sure": sure})
    (hit,) = found(s.issues, "proofread" if sure else "proofread_unsure")
    assert (hit.replacement, hit.ticked) == ("castes", sure) and hit.id not in s.replayed
    assert hit in [i for groups in s.sections.values() for g in groups for i in g.issues]  # shown for review


def test_update_repeats_and_declines_the_same_listed_fix(tmp_path):
    same = {"replace": "castes"}
    (hit,) = found((s := clean_then_update(tmp_path, same, same)).issues, "proofread")
    assert hit.ticked and hit.id in s.replayed
    (hit,) = found((s := clean_then_update(tmp_path, same, same, pick=False)).issues, "proofread")
    assert not hit.ticked and hit.id not in s.replayed


def test_update_without_declined_findings_in_the_log_keeps_the_entry_ticked(tmp_path):
    same = {"replace": "castes"}
    s = clean_then_update(tmp_path, same, same, pick=False, drop=("declined",))
    (hit,) = found(s.issues, "proofread")
    assert hit.ticked and hit.id not in s.replayed


@pytest.mark.parametrize("second", ["castles", "castes"])
@pytest.mark.parametrize("sure", [True, False])
def test_update_types_again_what_you_typed_over_a_listed_fix(tmp_path, second, sure):
    s = clean_then_update(tmp_path, {"replace": "castles"}, {"replace": second, "sure": sure}, custom="kings")
    (hit,) = found(s.issues, "proofread" if sure else "proofread_unsure")
    assert hit.replacement == "kings" and hit.ticked and hit.id in s.replayed


def test_auto_update_writes_the_corrected_list(tmp_path):
    clean_then_update(tmp_path, {"replace": "castles"}, {"replace": "castes"})
    new, lst = str(tmp_path / "new.epub"), str(tmp_path / "f.jsonl")
    argv = ["clean", "--auto", new, "--fixes", lst, "--update", str(tmp_path / "one.epub")]
    assert main([*argv, "-o", str(tmp_path / "two.epub")]) == 0
    cleaned = EpubBook(tmp_path / "two.epub")
    cleaned.load("en")
    assert "The warrior castes ruled." in chapter_text(cleaned)
