"""Finding a Kobo, copying books to it, and ejecting it (no real device needed)."""

from __future__ import annotations

import subprocess
import zipfile
from pathlib import Path

import pytest

from samples import CH1, make_epub, make_meta_epub
from sift.device import kobo
from sift.device.kobo import KOBO_ENV, Kobo, eject, existing_copy, find_kobo, linux_mounts, send


@pytest.fixture()
def device(tmp_path, monkeypatch):
    """A folder that looks like a Kobo drive."""
    root = tmp_path / "KOBOeReader"
    (root / ".kobo").mkdir(parents=True)
    monkeypatch.setenv(KOBO_ENV, str(root))
    return Kobo(root, root.name)


def test_find_kobo(device, tmp_path, monkeypatch):
    assert find_kobo() == device
    monkeypatch.setenv(KOBO_ENV, str(tmp_path))  # no .kobo folder: not a Kobo
    assert find_kobo() is None


def test_linux_mounts_parsing():
    text = "/dev/sdb1 /media/me/KOBO\\040eReader vfat rw 0 0\nproc /proc proc rw 0 0\n"
    assert linux_mounts(text)[0] == ("/dev/sdb1", Path("/media/me/KOBO eReader"), "vfat")


def test_send_as_kepub(device, tmp_path):
    book = make_epub(tmp_path / "Story.epub", ch1=CH1)
    dest, replaced, _ = send(book, device, as_kepub=True)
    assert dest == device.root / "Story.kepub.epub" and not replaced
    with zipfile.ZipFile(dest) as zf:
        assert b"koboSpan" in zf.read("OEBPS/Text/ch1.xhtml")
    assert not [p for p in device.root.iterdir() if p.name.endswith(".part")]
    assert book.exists()  # the library copy stays where it is


def test_send_replaces_older_copy_in_its_folder(device, tmp_path):
    (device.root / "Books").mkdir()
    old = device.root / "Books" / "Story.epub"
    old.write_bytes(b"old")
    book = make_epub(tmp_path / "Story.epub", ch1=CH1)
    assert existing_copy(device, "story.EPUB") == old
    dest, replaced, _ = send(book, device, as_kepub=False)
    assert (dest, replaced) == (old, True)
    assert old.read_bytes() == book.read_bytes()
    assert not (device.root / "Story.epub").exists()


def test_eject_linux(device, monkeypatch):
    calls = []
    monkeypatch.setattr(kobo.sys, "platform", "linux")
    monkeypatch.setattr(kobo, "linux_mounts", lambda: [("/dev/sdb1", device.root, "vfat")])
    monkeypatch.setattr(kobo.shutil, "which", lambda name: "/usr/bin/" + name)

    def fake_run(cmd, **kw):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(kobo.subprocess, "run", fake_run)
    ok, message = eject(device)
    assert ok and "ejected" in message
    assert calls == [["udisksctl", "unmount", "-b", "/dev/sdb1"], ["udisksctl", "power-off", "-b", "/dev/sdb1"]]


def test_eject_failure_message(device, monkeypatch):
    monkeypatch.setattr(kobo.sys, "platform", "darwin")
    monkeypatch.setattr(
        kobo.subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1, "", "Volume busy")
    )
    ok, message = eject(device)
    assert not ok and "Volume busy" in message and "file manager" in message


def test_names_a_kobo_can_store():
    from sift.device.kobo import device_name

    assert device_name(Path("Re:Zero.epub"), False) == "Re-Zero.epub"  # FAT refuses ":"
    assert device_name(Path("Book: Two? *.kepub.epub"), False) == "Book - Two.kepub.epub"
    assert device_name(Path("Story.EPUB"), True) == "Story.kepub.epub"


def _sideload(device, rel, src):
    path = device.root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(src.read_bytes())
    return path


def _reading_db(device, rel, percent):
    import sqlite3

    con = sqlite3.connect(device.root / ".kobo" / "KoboReader.sqlite")
    con.execute("CREATE TABLE content (ContentID, ContentType, ReadStatus, ___PercentRead, DateLastRead)")
    con.execute("CREATE TABLE Bookmark (VolumeID)")
    con.execute("INSERT INTO content VALUES (?, 6, 0, ?, NULL)", (f"file:///mnt/onboard/{rel}", percent))
    con.commit()
    con.close()


def test_send_replaces_the_same_book_under_another_name(device, tmp_path):
    book = make_meta_epub(tmp_path / "Story.epub")
    old = _sideload(device, "Author/Story - Author.epub", book)
    _reading_db(device, "Other.epub", 0)  # the Kobo knows its books, and this one is unread
    dest, replaced, kept = send(book, device, as_kepub=True)
    assert dest == device.root / "Author" / "Story - Author.kepub.epub" and replaced and kept is None
    assert not old.exists()


def test_send_keeps_a_copy_you_have_started(device, tmp_path):
    book = make_meta_epub(tmp_path / "Story.epub")
    old = _sideload(device, "Author/Story - Author.epub", book)
    _reading_db(device, "Author/Story - Author.epub", 12)
    dest, replaced, kept = send(book, device, as_kepub=True)
    assert kept == old and old.exists() and dest.exists() and not replaced


def test_send_leaves_other_books_alone(device, tmp_path):
    other = _sideload(device, "Other.epub", make_epub(tmp_path / "Other.epub", ch1=CH1))
    book = make_meta_epub(tmp_path / "Story.epub")
    dest, replaced, kept = send(book, device, as_kepub=False)
    assert other.exists() and dest == device.root / "Story.epub" and not replaced and kept is None


def test_new_books_go_in_the_chosen_folder(device, tmp_path):
    from sift.files.settings import Defaults, save_defaults

    save_defaults(Defaults(kobo_folder="books/../.hidden/novels"))
    book = make_epub(tmp_path / "Story.fixed.epub", ch1=CH1)
    dest, _, _ = send(book, device, as_kepub=False)
    assert dest == device.root / "books" / "novels" / "Story.epub"  # no '..', no hidden folder, no '.fixed'


def test_a_book_stored_on_the_kobo_is_never_touched(device, tmp_path):
    from sift.device.kobo import has_copy

    own = _sideload(device, "Book.epub", make_meta_epub(tmp_path / "s.epub"))
    before = own.read_bytes()
    assert not has_copy(device, own)
    dest, _, kept = send(own, device, as_kepub=True)  # it matches itself by title and authors
    assert own.read_bytes() == before and dest == device.root / "Book.kepub.epub" and kept is None
    fixed = device.root / "Book.fixed.epub"
    fixed.write_bytes(make_epub(tmp_path / "f.epub", ch1=CH1).read_bytes())
    dest, replaced, _ = send(fixed, device, as_kepub=False)  # '.fixed' must not map onto the original
    assert own.read_bytes() == before and (dest, replaced) == (fixed, False)


def test_placeholder_and_series_details_keep_books_apart():
    from sift.device.kobo import _book_key
    from sift.epub.metadata import BookMeta

    assert _book_key(BookMeta(title="Untitled", authors=["Jo"])) is None
    assert _book_key(BookMeta(title="Story", authors=["Unknown"])) is None
    one, two = (BookMeta(title="Saga", authors=["Jo"], series="S", series_index=n) for n in "12")
    assert _book_key(one) != _book_key(two)
    same = BookMeta(title="SAGA", authors=["Jo"], series="S", series_index="1")  # red herring: only the case differs
    assert _book_key(one) == _book_key(same)


def test_placeholder_books_do_not_replace_each_other(device, tmp_path, monkeypatch):
    from sift.epub.metadata import BookMeta

    monkeypatch.setattr(kobo, "peek_metadata", lambda p: BookMeta(title="Untitled", authors=["Unknown"]))
    other = _sideload(device, "Other.epub", make_epub(tmp_path / "Other.epub", ch1=CH1))
    before = other.read_bytes()
    dest, replaced, _ = send(make_meta_epub(tmp_path / "New.epub"), device, as_kepub=False)
    assert other.read_bytes() == before and dest == device.root / "New.epub" and not replaced


def test_a_case_only_difference_never_deletes_the_new_copy(device, tmp_path):
    book = make_meta_epub(tmp_path / "Bar.epub")
    old = _sideload(device, "Foo.EPUB", book)
    _reading_db(device, "Other.epub", 0)
    dest, replaced, kept = send(book, device, as_kepub=False)
    assert dest == old and dest.exists() and replaced and kept is None  # on FAT, 'Foo.epub' would be this same file


def test_a_different_book_with_the_target_name_survives(device, tmp_path):
    book = make_meta_epub(tmp_path / "Zed.epub")
    _sideload(device, "Story.epub", book)
    other = _sideload(device, "Story.kepub.epub", make_epub(tmp_path / "x.epub", ch1=CH1))
    before = other.read_bytes()
    _reading_db(device, "Other.epub", 0)
    dest, _, _ = send(book, device, as_kepub=True)
    assert other.read_bytes() == before and dest.name == "Story (2).kepub.epub"


@pytest.mark.parametrize("state", ["no database", "journal", "notes"])
def test_when_in_doubt_the_older_copy_stays(device, tmp_path, state):
    import sqlite3

    book = make_meta_epub(tmp_path / "Story.epub")
    old = _sideload(device, "Story - Author.epub", book)
    db = device.root / ".kobo" / "KoboReader.sqlite"
    if state != "no database":
        _reading_db(device, "Other.epub", 0)
    if state == "journal":
        db.with_name(db.name + "-wal").write_bytes(b"unsaved")
    if state == "notes":
        con = sqlite3.connect(db)
        con.execute("INSERT INTO Bookmark VALUES ('file:///mnt/onboard/Story - Author.epub')")
        con.commit()
        con.close()
    _, replaced, kept = send(book, device, as_kepub=True)
    assert kept == old and old.exists() and not replaced


def test_a_new_book_takes_your_rename_pattern(device, tmp_path):
    from sift.files.settings import Defaults, save_defaults

    save_defaults(Defaults(rename_pattern="{title}"))
    meta = kobo.peek_metadata(make_meta_epub(tmp_path / "x.epub"))
    dest, _, _ = send(make_meta_epub(tmp_path / "x.epub"), device, as_kepub=False)
    assert dest.name == kobo.safe_name(meta.title) + ".epub"


def test_send_dialog_warns_about_a_copy_under_another_name(device, tmp_path):
    from sift.device.kobo import has_copy

    book = make_meta_epub(tmp_path / "Story.epub")
    assert not has_copy(device, book)  # red herring: nothing there yet
    _sideload(device, "Author/Story - Author.epub", book)
    assert has_copy(device, book)
