"""Regression tests from the correctness, performance and robustness audit."""

from __future__ import annotations

import time
import zipfile
from pathlib import Path

import pytest

from font_samples import make_font
from samples import HEAD, TAIL, found, make_epub
from sift import cli
from sift.clean.apply import apply_fixes, remove_block
from sift.clean.cache import load_scan, save_scan, scan_key
from sift.clean.markup import repair_markup
from sift.clean.rules import parse_rules
from sift.clean.scan import scan
from sift.common.config import Config, read_words
from sift.common.errors import EpubError
from sift.device.fonts import read_fonts
from sift.epub.book import EpubBook
from sift.epub.metadata import peek_metadata
from sift.epub.writer import write_epub
from sift.files.library import list_books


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
    assert cli.main([str(src), "--report-only", "--no-spelling"]) == 0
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
    start = time.perf_counter()
    issues = scan(book, Config(lang="en", spelling=False))
    assert time.perf_counter() - start < 10  # was minutes: each match searched all text before it
    assert len(found(issues, "space_before")) >= 8000 and len(found(issues, "repeat")) == 4000


async def test_review_labels_stay_right_after_partial_refresh(scanned):
    from sift.clean.scan import group_issues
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
