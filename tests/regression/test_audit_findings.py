"""Regression tests from the correctness, performance and robustness audit."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from font_samples import make_font
from samples import CH1, HEAD, TAIL, found, make_epub
from sift import cli, session
from sift.clean.apply import apply_fixes, remove_block
from sift.clean.markup import repair_markup
from sift.clean.rules import EXAMPLE, book_paragraphs, parse_rules, report
from sift.common.config import Config, read_words
from sift.common.constants import MAX_PACKAGE
from sift.common.errors import EpubError
from sift.detect.cache import load_scan, save_scan, scan_key
from sift.detect.scan import scan
from sift.device.fonts import read_fonts
from sift.device.reader import KOBO_ENV, Reader, send
from sift.epub.book import EpubBook
from sift.epub.metadata import apply_metadata, peek_metadata, read_metadata, with_changes
from sift.epub.writer import write_epub
from sift.files.library import final_name, list_books, write_in_place
from sift.files.rename import rename_book
from sift.session import sending
from timing import assert_no_slower, timed


def load(path: Path) -> EpubBook:
    book = EpubBook(path)
    book.load("en")
    return book


def chapter(book_path: Path) -> str:
    return EpubBook(book_path).data["OEBPS/Text/ch1.xhtml"].decode()


def rules(text: str):
    parsed, problems = parse_rules(text)
    assert problems == []
    return parsed


# Data safety


NESTED = (
    HEAD
    + "<div>Please support the translator!<p>The real story begins here.</p><p>More story.</p></div>"
    + "<p><div>Story text inside a div.</div></p>"
    + TAIL
)


def test_junk_block_holding_paragraphs_is_never_removed(tmp_path):
    book = load(make_epub(tmp_path / "n.epub", ch1=NESTED))
    cfg = Config(
        lang="en",
        spelling=False,
        rules=rules("[[rule]]\nfind = 'please support the translator!'\nignore_case = true\nremove_paragraph = true"),
    )
    issues = scan(book, cfg)
    assert [i.f.op for i in found(issues, "user_rule")] == ["note"]  # reported, not removed
    assert not found(issues, "empty_p")  # '<p><div>text</div></p>' is not empty
    apply_fixes([i for i in issues if i.default], book)
    write_epub(book, tmp_path / "out.epub")
    text = chapter(tmp_path / "out.epub")
    assert "The real story begins here." in text and "Story text inside a div." in text


def test_remove_block_refuses_nested_paragraphs(tmp_path):
    book = load(make_epub(tmp_path / "n.epub", ch1=NESTED))
    div = next(p for p in book.paragraphs() if p.text.startswith("Please")).block
    assert remove_block(div) is False


def test_markup_repair_keeps_the_books_own_contents_nav(tmp_path):
    nav = (
        HEAD.replace("<title>t</title>", "<title>Contents</title>")
        + '<nav epub:type="toc" id="toc"><h1>Contents</h1><ol><li><a href="ch1.xhtml">One</a></li></ol></nav>'
        + '<nav class="menu"><a href="ch1.xhtml">Contents</a></nav>'  # a scraped menu: still removed
        + TAIL
    )
    book = load(make_epub(tmp_path / "nav.epub", ch1=nav))
    fixes = repair_markup(book, apply=True)
    assert [f.kind for f in fixes if f.doc.endswith("ch1.xhtml")] == ["website navigation bar removed"]
    write_epub(book, tmp_path / "out.epub")
    text = chapter(tmp_path / "out.epub")
    assert 'epub:type="toc"' in text and "menu" not in text


def test_merge_never_joins_the_wrong_paragraph(tmp_path):
    ch = (
        HEAD
        + "<p>She walked down the long and winding road toward the village and</p>"
        + "<p>then she stopped to rest.</p><p>A new scene began.</p>"
        + TAIL
    )
    book = load(make_epub(tmp_path / "m.epub", ch1=ch))
    cfg = Config(
        lang="en", spelling=False, rules=rules("[[rule]]\nfind = 'then she stopped to rest.'\nremove_paragraph = true")
    )
    issues = scan(book, cfg)
    picked = found(issues, "split_para") + found(issues, "user_rule")
    assert {i.f.op for i in picked} == {"merge_next", "remove_block"}
    applied, skipped = apply_fixes(picked, book)
    assert [i.f.op for i in applied] == ["remove_block"] and "could not merge_next" in skipped[0]
    write_epub(book, tmp_path / "out.epub")
    assert "<p>A new scene began.</p>" in chapter(tmp_path / "out.epub")  # not glued onto the first


def test_duplicate_zip_entries_use_the_first_one(tmp_path):
    path = make_epub(tmp_path / "d.epub")
    with zipfile.ZipFile(path, "a") as zf, pytest.warns(UserWarning):
        zf.writestr("OEBPS/Styles/s.css", "second copy")
    assert EpubBook(path).data["OEBPS/Styles/s.css"] == b"p{text-indent:1em}"


def test_backups_never_overwrite_older_backups(tmp_path):
    out = tmp_path / "b.fixed.epub"
    for version in ("one", "two", "three"):
        out.write_text(version)
        cli.backup(out)
    assert (tmp_path / "b.fixed.epub.bak").read_text() == "one"
    assert (tmp_path / "b.fixed.epub.2.bak").read_text() == "two"
    assert (tmp_path / "b.fixed.epub.3.bak").read_text() == "three"


# Damaged files and folders


def corrupt(path: Path, member: str = "OEBPS/Text/ch1.xhtml") -> Path:
    """Overwrite part of one member's compressed data (the ZIP directory stays readable)."""
    with zipfile.ZipFile(path) as zf:
        info = zf.getinfo(member)
    raw = bytearray(path.read_bytes())
    start = info.header_offset + 30 + len(info.filename.encode()) + len(info.extra)
    raw[start + 5 : start + 40] = b"\xff" * 35
    path.write_bytes(bytes(raw))
    return path


def test_damaged_zip_is_an_epub_error_and_auto_goes_on(tmp_path, capsys):
    bad = corrupt(make_epub(tmp_path / "bad.epub"))
    good = make_epub(tmp_path / "good.epub")
    with pytest.raises(EpubError):
        EpubBook(bad)
    assert cli.main([str(bad), str(good), "--auto", "--no-spelling"]) == 1
    assert (tmp_path / "good.fixed.epub").exists() and "Error with bad.epub" in capsys.readouterr().err


def test_damaged_package_file_shows_as_unreadable_in_library(tmp_path):
    lib = tmp_path / "lib"
    lib.mkdir()
    corrupt(make_epub(lib / "bad.epub"), "OEBPS/content.opf")
    make_epub(lib / "good.epub")
    books = {b.path.name: b for b in list_books(lib)}
    assert books["bad.epub"].meta is None and books["good.epub"].meta is not None
    assert peek_metadata(lib / "bad.epub") is None


async def test_library_survives_a_missing_folder(tmp_path):
    from sift.tui.library import LibraryApp

    app = LibraryApp(tmp_path / "unplugged")
    async with app.run_test() as pilot:
        await pilot.pause()
        assert app.books == [] and app.is_running


def test_scan_works_when_the_cache_folder_is_unusable(tmp_path, monkeypatch, capsys):
    (tmp_path / "blocked").write_text("a file where the cache folder should be")
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "blocked"))
    src = make_epub(tmp_path / "c.epub")
    assert cli.main(["report", str(src), "--no-spelling"]) == 0
    assert "== " in capsys.readouterr().out


def test_saved_scan_does_not_repeat_warnings(tmp_path):
    book = load(make_epub(tmp_path / "w.epub"))
    cfg = Config(lang="en", spelling=False, warnings=["rules.toml rule 2: bad"])
    key = scan_key(book.path, cfg)
    save_scan(key, scan(book, cfg), cfg.warnings)
    again = Config(lang="en", spelling=False, warnings=["rules.toml rule 2: bad"])
    assert load_scan(key, load(book.path), again) is not None
    assert again.warnings.count("rules.toml rule 2: bad") == 1


def test_word_list_in_another_encoding_still_loads(tmp_path):
    path = tmp_path / "ignore.txt"
    path.write_bytes("Zarquon\ncaf\xe9\n".encode("latin-1"))
    assert "zarquon" in read_words(path)
    assert read_words(tmp_path) == set()  # a folder, not a file


def test_damaged_fonts_are_reported_not_fatal(tmp_path):
    import io

    from fontTools.ttLib import TTFont

    font = TTFont(io.BytesIO(make_font()))
    del font["name"]  # loads fine, but has no family name table
    buf = io.BytesIO()
    font.save(buf)
    (tmp_path / "noname.ttf").write_bytes(buf.getvalue())
    with zipfile.ZipFile(tmp_path / "pack.zip", "w") as zf:
        zf.writestr("Good-Regular.ttf", make_font("Good Sans"))
    corrupt(tmp_path / "pack.zip", "Good-Regular.ttf")
    families, problems = read_fonts([tmp_path])
    assert families == [] and len(problems) == 2
    assert any("noname.ttf" in p for p in problems) and any("pack.zip" in p for p in problems)


# Speed on big inputs


def test_one_huge_paragraph_is_checked_in_linear_time(tmp_path):
    line = 'He said , "It was the the end ."Then www.site.com/x. Mr. Smith walked , quickly'
    body = "<p>" + "<br/>".join(f"{line} {k}." for k in range(4000)) + "</p>"  # about 400 KB
    book = load(make_epub(tmp_path / "huge.epub", ch1=HEAD + body + TAIL))
    split = "".join(f"<p>{line} {k}.</p>" for k in range(4000))  # the same text in ordinary paragraphs
    split_book = load(make_epub(tmp_path / "split.epub", ch1=HEAD + split + TAIL))
    usual, _ = timed(lambda: scan(split_book, Config(lang="en", spelling=False)))
    odd, issues = timed(lambda: scan(book, Config(lang="en", spelling=False)))
    assert_no_slower(odd, usual)  # was minutes: each match searched all text before it
    assert len(found(issues, "space_before")) >= 8000 and len(found(issues, "repeat")) == 4000


async def test_review_labels_stay_right_after_partial_refresh(scanned):
    from sift.detect.scan import group_issues
    from sift.tui.app import FixerApp, IssueTree

    book, _, issues = scanned
    app = FixerApp(book, group_issues(issues))
    async with app.run_test(size=(140, 45)) as pilot:
        await pilot.pause()
        tree = app.screen.query_one(IssueTree)
        await pilot.press("down", "enter", "down", "x", "up", "x", "a", "down", "down", "x", "n")
        await pilot.pause()
        stack = list(tree.root.children)
        while stack:  # every label must match a fresh one
            node = stack.pop()
            if node.data:
                assert str(node.label) == str(app.screen.label(node.data))
            stack.extend(node.children)


# Second correctness audit (AUDIT-CORRECTNESS.md, November 2026)


def book_with(path: Path, title: str, authors: str = "", ch1: str = CH1) -> Path:
    """A sample book with this title and these authors ('A & B')."""
    raw = make_epub(path.with_name("src-" + path.name), ch1=ch1)
    book = EpubBook(raw)
    apply_metadata(book, with_changes(read_metadata(book), {"title": title, "authors": authors}))
    write_epub(book, path)
    raw.unlink()
    return path


@pytest.fixture()
def kobo_device(tmp_path, monkeypatch):
    root = tmp_path / "KOBOeReader"
    (root / ".kobo").mkdir(parents=True)
    monkeypatch.setenv(KOBO_ENV, str(root))
    monkeypatch.setattr(sending, "eject", lambda k: (True, "ejected"))
    return Reader(root, root.name)


def test_kobo_keeps_a_different_book_with_the_same_file_name(tmp_path, kobo_device):  # BUG-001
    theirs = kobo_device.root / "Series A" / "Volume 1.epub"
    theirs.parent.mkdir()
    book_with(theirs, "Dawn", "Alice")
    before = theirs.read_bytes()
    dest, replaced, kept = send(book_with(tmp_path / "Volume 1.epub", "Night", "Bob"), kobo_device, as_kepub=False)
    assert theirs.read_bytes() == before and dest != theirs and not replaced and kept is None
    assert peek_metadata(dest).title == "Night"


def test_kobo_still_replaces_the_same_book_in_place(tmp_path, kobo_device):  # BUG-001 red herring
    ours = book_with(kobo_device.root / "Story.epub", "Story | Light Novel World", "Alice")  # before cleaning
    dest, replaced, _ = send(book_with(tmp_path / "Story.epub", "Story", "Alice"), kobo_device, as_kepub=False)
    assert dest == ours and replaced and peek_metadata(ours).title == "Story"  # the reading position stays


def test_kobo_conversion_on_the_device_keeps_a_different_book(tmp_path, kobo_device):  # BUG-001
    stored = book_with(kobo_device.root / "Story.epub", "Story", "Alice")
    other = book_with(kobo_device.root / "Story.kepub.epub", "Another", "Bob")
    before = other.read_bytes()
    dest, _, _ = send(stored, kobo_device, as_kepub=True)
    assert other.read_bytes() == before and dest.name == "Story (2).kepub.epub"


def test_case_only_rename_never_replaces_another_book(tmp_path):  # BUG-002
    lib = tmp_path / "lib"
    lib.mkdir()
    ours = book_with(lib / "story.epub", "Story")
    theirs = book_with(lib / "Story.epub", "Another Book")
    if (lib / "STORY.epub").exists():
        pytest.skip("needs a case-sensitive file system")
    new = rename_book(ours, "{title}")
    assert new.name == "Story (2).epub" and peek_metadata(new).title == "Story"
    assert peek_metadata(theirs).title == "Another Book"


def test_case_only_rename_still_renames(tmp_path):  # BUG-002 red herring
    lib = tmp_path / "lib"
    lib.mkdir()
    new = rename_book(book_with(lib / "story.epub", "Story"), "{title}")
    assert new.name == "Story.epub" and [p.name for p in lib.iterdir()] == ["Story.epub"]


def test_listing_skips_a_package_file_bomb(tmp_path):  # SEC-001
    lib = tmp_path / "lib"
    lib.mkdir()
    bomb = lib / "bomb.epub"
    with zipfile.ZipFile(bomb, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("META-INF/container.xml", EpubBook(make_epub(tmp_path / "x.epub")).data["META-INF/container.xml"])
        with zf.open("OEBPS/content.opf", "w") as fh:  # valid XML: only its size gives it away
            fh.write(b'<package xmlns="http://www.idpf.org/2007/opf" version="2.0"><metadata ')
            fh.write(b'xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>Bomb</dc:title></metadata>')
            for _ in range(MAX_PACKAGE // (1 << 20) + 1):  # just over the limit; a real bomb is far bigger
                fh.write(b" " * (1 << 20))
            fh.write(b"</package>")
    book_with(lib / "fine.epub", "Fine")
    books = {b.path.name: b for b in list_books(lib)}
    assert books["bomb.epub"].meta is None and books["fine.epub"].meta.title == "Fine"


def test_absurdly_deep_chapter_is_skipped_not_fatal(tmp_path):  # BUG-003
    deep = HEAD + "<p>" + "<span>" * 2000 + "Deep." + "</span>" * 2000 + "</p>" + TAIL
    s = session.scan_book(make_epub(tmp_path / "deep.epub", ch1=deep), session.ScanOptions())
    assert [d.href for d in s.book.docs if d.in_spine] == ["OEBPS/Text/ch2.xhtml"]  # the other chapter is read
    assert any("ch1.xhtml: elements nested more than 500 deep" in n.text for n in s.notes)


def test_deep_but_real_nesting_is_still_read(tmp_path):  # BUG-003 red herring
    nested = HEAD + "<div>" * 60 + "<p>It was was cold .</p>" + "</div>" * 60 + TAIL
    book = load(make_epub(tmp_path / "nested.epub", ch1=nested))
    assert found(scan(book, Config(lang="en", spelling=False)), "repeat")


def test_auto_carries_on_after_an_unexpected_error(tmp_path, monkeypatch, capsys):  # BUG-004
    bad, good = make_epub(tmp_path / "bad.epub"), make_epub(tmp_path / "good.epub")
    real = session.scan_book

    def scan_book(src, a, progress=session.no_progress):
        if src.name == "bad.epub":
            raise ValueError("odd book")
        return real(src, a, progress)

    monkeypatch.setattr(session, "scan_book", scan_book)
    assert cli.main([str(bad), str(good), "--auto", "--no-spelling"]) == 1
    assert (tmp_path / "good.fixed.epub").exists() and not (tmp_path / "bad.fixed.epub").exists()
    assert "Error with bad.epub: unexpected error ValueError('odd book')" in capsys.readouterr().err


def test_rule_after_a_line_break_is_offered_and_applied(tmp_path):  # BUG-005
    page = HEAD + "<p>He nodded.<br/>[TL: a note] Then left.</p><p>Bye [TL: b]<br/>now.</p>" + TAIL
    book = load(make_epub(tmp_path / "br.epub", ch1=page))
    tl_note = rules(EXAMPLE)[:1]
    issues = found(scan(book, Config(lang="en", spelling=False, rules=tl_note)), "user_rule")
    assert [i.original for i in issues] == ["[TL: a note] ", " [TL: b]"]
    assert report(tl_note, "T", "br.epub", book_paragraphs(book))[0].count == len(issues)  # sift rules agrees
    apply_fixes(issues, book)
    write_epub(book, tmp_path / "out.epub")
    text = chapter(tmp_path / "out.epub")
    assert "<p>He nodded.<br/>Then left.</p>" in text and "<p>Bye<br/>now.</p>" in text


def test_rule_never_reaches_across_a_line_break(tmp_path):  # BUG-005 red herring
    fix = rules('[[rule]]\nfind = "Gu\\\\s+master"\nreplace = "Gu Master"\nregex = true')
    book = load(make_epub(tmp_path / "gu.epub", ch1=HEAD + "<p>The Gu<br/>master. A Gu\n master.</p>" + TAIL))
    issues = found(scan(book, Config(lang="en", spelling=False, rules=fix)), "user_rule")
    assert [i.original for i in issues] == ["Gu\n master"]  # a newline in the source text is no <br>


def test_text_written_straight_into_the_page_is_checked(tmp_path):  # BUG-006
    page = HEAD.replace("<body>\n", "<body>") + (
        "Visit www.novelfull.com for more. He said hello .<br/>Then<section>It was was cold .</section>" + TAIL
    )
    book = load(make_epub(tmp_path / "loose.epub", ch1=page))
    issues = scan(book, Config(lang="en", spelling=False))
    assert found(issues, "watermark") and found(issues, "space_before") and found(issues, "repeat")
    applied, _ = apply_fixes([i for i in issues if i.default], book)
    write_epub(book, tmp_path / "out.epub")
    text = chapter(tmp_path / "out.epub")
    assert "novelfull" not in text and "said hello.<br/>Then<section>It was cold.</section>" in text


def test_a_page_of_nothing_but_junk_keeps_its_body(tmp_path):  # BUG-006 red herring
    book = load(make_epub(tmp_path / "junk.epub", ch1=HEAD + "Read more at www.novelfull.com" + TAIL))
    issues = scan(book, Config(lang="en", spelling=False))
    assert not [i for i in issues if i.f.op == "remove_block"]  # a note at most: <body> is never deleted
    apply_fixes([i for i in issues if i.default], book)
    assert book.docs[0].tree.xpath("//*[local-name()='body']")


def test_containers_holding_only_paragraphs_add_none(tmp_path):  # BUG-006 red herring
    plain = load(make_epub(tmp_path / "a.epub", ch1=HEAD + "<p>One.</p><p>Two.</p>" + TAIL))
    wrapped = load(make_epub(tmp_path / "b.epub", ch1=HEAD + "<section>\n<p>One.</p>\n<p>Two.</p>\n</section>" + TAIL))
    assert [p.text for p in wrapped.docs[0].paragraphs] == [p.text for p in plain.docs[0].paragraphs]


def test_long_names_keep_their_own_final_names(tmp_path):  # BUG-007
    lib = tmp_path / "lib"
    lib.mkdir()
    stem = "長" * 78  # 234 bytes: the two names differ only at the end
    one, two = book_with(lib / f"{stem}一.epub", "One"), book_with(lib / f"{stem}二.epub", "Two")
    for src in (one, two):
        final, _, displaced, _ = write_in_place(src, "epub", lambda out, src=src: out.write_bytes(src.read_bytes()))
        assert final == src and displaced is None
    assert {p.name for p in lib.iterdir() if p.is_file()} == {one.name, two.name}


def test_a_shortened_kepub_name_never_displaces_another_book(tmp_path):  # BUG-007
    lib = tmp_path / "lib"
    lib.mkdir()
    src = book_with(lib / ("長" * 82 + ".epub"), "Long")  # 251 bytes: '.kepub.epub' can't fit
    taken = lib / final_name(src, "kepub")
    book_with(taken, "Another Book")
    final, _, displaced, _ = write_in_place(src, "kepub", lambda out: out.write_bytes(src.read_bytes()))
    assert displaced is None and final != taken and peek_metadata(taken).title == "Another Book"


def test_every_kobo_copy_follows_the_kepub_setting(tmp_path, kobo_device):  # BUG-008
    from sift.files.settings import Defaults, save_defaults

    src = make_epub(tmp_path / "Story.epub")
    req = session.BatchRequest([src], "epub", False, True, False)
    session.run_batch(req, session.ScanOptions())
    assert (kobo_device.root / "Story.kepub.epub").exists()  # default: send EPUBs as KEPUB
    assert (tmp_path / "Story.epub").exists()  # the saved file keeps the format you picked
    save_defaults(Defaults(kobo_as_kepub=False))
    session.send_to_reader(make_epub(tmp_path / "Other.epub"))
    assert (kobo_device.root / "Other.epub").exists()
    assert session.kobo_wants_kepub("epub") is False and session.kobo_wants_kepub("kepub") is True  # --format wins
