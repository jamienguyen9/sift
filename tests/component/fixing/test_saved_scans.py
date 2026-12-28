"""Saved scans: reused when nothing changed, ignored when anything did, picks remembered."""

from __future__ import annotations

from samples import CH1, make_epub
from sift import cli, cliargs
from sift.checkers import all_checkers
from sift.checkers.base import Checker
from sift.clean.issues import Finding, Issue
from sift.common.config import Config
from sift.detect import cache
from sift.detect.cache import clear_cache, load_scan, save_choices, save_scan, scan_key
from sift.epub.book import EpubBook
from sift.session import scanning


def scanned_once(tmp_path, monkeypatch):
    """Scan the sample through the CLI (which saves it), then make any real scan fail."""
    src = make_epub(tmp_path / "Story.epub", ch1=CH1)
    a = cliargs.parse([str(src)])
    first = cli.scan_book(src, a)
    monkeypatch.setattr(scanning, "scan", lambda *args, **kw: (_ for _ in ()).throw(AssertionError("scanned again")))
    return src, a, first


def test_second_scan_comes_from_the_cache(tmp_path, monkeypatch, capsys):
    src, a, first = scanned_once(tmp_path, monkeypatch)
    second = cli.scan_book(src, a)
    assert "Used the saved scan" in capsys.readouterr().err  # notes go to stderr, the report to stdout
    assert [(i.checker.id, i.original, i.replacement, i.default) for i in second.issues] == [
        (i.checker.id, i.original, i.replacement, i.default) for i in first.issues
    ]
    assert second.issues[0].para is not first.issues[0].para  # tied to the newly loaded book


def test_cache_misses(tmp_path, monkeypatch):
    src, a, _ = scanned_once(tmp_path, monkeypatch)
    calls = []
    monkeypatch.setattr(scanning, "scan", lambda *args, **kw: calls.append(1) or [])
    cli.scan_book(src, cliargs.parse([str(src), "--no-cache"]))
    cli.scan_book(src, cliargs.parse([str(src), "--no-spelling"]))  # other settings
    src.write_bytes(make_epub(tmp_path / "other.epub", ch1=CH1.replace("Hermione", "Harriet")).read_bytes())
    cli.scan_book(src, a)  # the book changed
    assert len(calls) == 3


def test_choices_and_ignored_words(tmp_path, monkeypatch):
    src, a, first = scanned_once(tmp_path, monkeypatch)
    spelling = [i for i in first.issues if i.checker.id == "spelling"]
    picked = {first.issues[0].id}
    first.issues[1].custom = "my fix"
    save_choices(first.cache_key, first.issues, picked)
    again = cli.scan_book(src, a)
    assert {i.id for i in again.issues if i.default} == picked
    assert next(i for i in again.issues if i.id == first.issues[1].id).custom == "my fix"
    (tmp_path / "config" / "sift").mkdir(parents=True, exist_ok=True)
    (tmp_path / "config" / "sift" / "ignore.txt").write_text(spelling[0].f.group + "\n")
    after = cli.scan_book(src, a)  # ignoring a word does not need a new scan
    assert spelling[0].f.group not in {i.f.group for i in after.issues if i.checker.id == "spelling"}


def test_saved_scan_must_fit_the_book(scanned, tmp_path):
    book, cfg, issues = scanned
    key = scan_key(book.path, cfg)
    save_scan(key, issues, [])
    para = issues[0].para
    para.text = "changed " + para.text  # pretend the book no longer matches
    assert load_scan(key, book, Config(lang="en")) is None
    assert load_scan("no-such-key", book, cfg) is None


def test_old_scans_are_pruned_and_cleared(scanned, monkeypatch):
    book, cfg, issues = scanned
    monkeypatch.setattr(cache, "MAX_ENTRIES", 2)
    for k in range(4):
        save_scan(f"key{k}", issues[:3], [])
    assert len(list(cache.cache_dir().glob("*.json.gz"))) == 2
    assert clear_cache() == 2 and not list(cache.cache_dir().glob("*.json.gz"))


class Lookup(Checker):
    """A checker that needs setting up before its fixes can be applied, as your rules do."""

    id, ready = "lookup", False

    def restore(self, book, cfg):
        self.ready = True


def test_every_checker_is_set_up_again_after_a_saved_scan(tmp_path, monkeypatch):
    src = make_epub(tmp_path / "Story.epub", ch1=CH1)
    book, cfg = EpubBook(src), Config()
    book.load("en")
    monkeypatch.setattr(cache, "all_checkers", lambda: [*all_checkers(), Lookup])
    issue = Issue(0, Lookup(), book.docs[0].paragraphs[0], Finding(0, 0, "x", "g", "m"), "", True)
    save_scan("k", [issue], [])
    (back,) = load_scan("k", book, cfg)
    assert back.checker.ready
