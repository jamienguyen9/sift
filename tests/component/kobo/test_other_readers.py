"""PocketBooks, KOReader's reading progress, and the send folder (no real device needed)."""

from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path

import pytest

from samples import CH1, make_epub, make_meta_epub
from sift import session
from sift.common.filenames import with_format
from sift.device.koreader import koreader_started, partial_md5
from sift.device.reader import FOLDER, KOBO, KOBO_ENV, POCKETBOOK, Reader, find_reader, find_target, send
from sift.files.settings import Defaults, set_library
from sift.session import sending
from sift.tui.settings import check_send_folder


def _drive(tmp_path: Path, monkeypatch, *marks: str) -> Path:
    """A folder that looks like a USB drive with these folders at its root."""
    root = tmp_path / "DRIVE"
    for m in marks:
        (root / m).mkdir(parents=True)
    root.mkdir(exist_ok=True)
    monkeypatch.setenv(KOBO_ENV, str(root))
    return root


def _sideload(root: Path, rel: str, src: Path) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(src.read_bytes())
    return path


def _unread_kobo(root: Path) -> None:
    """A Kobo database that knows its books and has read none of them."""
    con = sqlite3.connect(root / ".kobo" / "KoboReader.sqlite")
    con.execute("CREATE TABLE content (ContentID, ContentType, ReadStatus, ___PercentRead, DateLastRead)")
    con.execute("CREATE TABLE Bookmark (VolumeID)")
    con.commit()
    con.close()


# Finding a reader


def test_a_pocketbook_is_found_by_its_system_folder(tmp_path, monkeypatch):
    root = _drive(tmp_path, monkeypatch, "system/config")
    assert find_reader() == Reader(root, "DRIVE", POCKETBOOK)


@pytest.mark.parametrize("marks", [(), ("system",), ("System Volume Information",)])
def test_an_ordinary_usb_drive_is_not_a_reader(tmp_path, monkeypatch, marks):
    _drive(tmp_path, monkeypatch, *marks)  # red herrings: a bare 'system' folder, a Windows drive
    assert find_reader() is None


def test_a_drive_with_a_kobo_folder_is_a_kobo(tmp_path, monkeypatch):
    root = _drive(tmp_path, monkeypatch, ".kobo", "system/config")  # newer Tolinos are Kobos inside
    assert find_reader() == Reader(root, "DRIVE", KOBO)


# Sending to a PocketBook


def test_a_pocketbook_gets_epub_even_when_kobos_get_kepub(tmp_path, monkeypatch):
    root = _drive(tmp_path, monkeypatch, "system/config")
    report = session.copy_to_reader(make_epub(tmp_path / "Story.epub", ch1=CH1), as_kepub=True, defaults=Defaults())
    assert not report.failed and (root / "Story.epub").exists() and not (root / "Story.kepub.epub").exists()


def test_a_pocketbook_keeps_a_copy_in_the_other_format(tmp_path, monkeypatch):
    root = _drive(tmp_path, monkeypatch, "system/config")
    book = make_meta_epub(tmp_path / "Story.epub")
    old = _sideload(root, "Books/Story - Author.kepub.epub", book)  # the other format: a separate file
    report = session.copy_to_reader(book, defaults=Defaults())
    assert old.exists()  # its own reading records aren't read, so it may have been started
    assert "can't tell whether you have started" in report.text


# KOReader's progress


def test_a_book_opened_in_koreader_is_kept(tmp_path, monkeypatch):
    root = _drive(tmp_path, monkeypatch, ".kobo")
    _unread_kobo(root)  # the Kobo's own app never opened it
    book = make_meta_epub(tmp_path / "Story.epub")
    old = _sideload(root, "Author/Story - Author.epub", book)
    (root / "Author" / "Story - Author.sdr").mkdir()
    _, replaced, kept = send(book, Reader(root, "DRIVE"), as_kepub=True)
    assert kept == old and old.exists() and not replaced


def test_another_books_koreader_folder_does_not_keep_this_one(tmp_path, monkeypatch):
    root = _drive(tmp_path, monkeypatch, ".kobo")
    _unread_kobo(root)
    book = make_meta_epub(tmp_path / "Story.epub")
    old = _sideload(root, "Author/Story - Author.epub", book)
    (root / "Author" / "Other.sdr").mkdir()  # red herring
    _, replaced, kept = send(book, Reader(root, "DRIVE"), as_kepub=True)
    assert kept is None and replaced and not old.exists()


def test_koreader_progress_in_its_docsettings_folder(tmp_path):
    root = tmp_path / "PB"
    book = _sideload(root, "Books/Story.kepub.epub", make_epub(tmp_path / "s.epub"))
    assert not koreader_started(root, book)
    (root / "applications/koreader/docsettings/mnt/ext1/Books/Story.kepub.sdr").mkdir(parents=True)
    assert koreader_started(root, book)


def test_koreader_progress_kept_by_book_fingerprint(tmp_path):
    root = tmp_path / "KOBO"
    book = _sideload(root, "Story.epub", make_epub(tmp_path / "s.epub"))
    hashed = root / ".adds/koreader/hashdocsettings"
    (hashed / "00" / ("0" * 32 + ".sdr")).mkdir(parents=True)  # red herring: another book
    assert not koreader_started(root, book)
    h = partial_md5(book)
    (hashed / h[:2] / f"{h}.sdr").mkdir(parents=True)
    assert koreader_started(root, book)


def test_koreaders_fingerprint_samples_1kb_at_growing_offsets(tmp_path):
    data = bytes(range(256)) * 80  # 20,480 bytes: samples at 0, 1 KB, 4 KB and 16 KB; 64 KB is past the end
    path = tmp_path / "book.epub"
    path.write_bytes(data)
    samples = b"".join(data[o : o + 1024] for o in (0, 1024, 4096, 16384))
    assert partial_md5(path) == hashlib.md5(samples).hexdigest()


# The send folder


def test_the_send_folder_is_used_when_no_reader_is_plugged_in(tmp_path, monkeypatch):
    folder = tmp_path / "Sync"
    folder.mkdir()
    assert find_target(str(folder)) == Reader(folder, "the send folder", FOLDER)
    root = _drive(tmp_path, monkeypatch, ".kobo")
    assert find_target(str(folder)) == Reader(root, "DRIVE", KOBO)  # a plugged-in reader wins


@pytest.mark.parametrize("text", ["", "relative/folder", "/no/such/folder"])
def test_a_send_folder_must_be_a_real_folder(text):
    assert find_target(text) is None


def test_the_send_folder_never_overlaps_the_library(tmp_path):
    library = tmp_path / "Books"
    (library / "Sync").mkdir(parents=True)
    for folder in (library, library / "Sync", tmp_path):  # same, inside, around
        assert find_target(str(folder), library) is None
    with pytest.raises(ValueError):
        set_library(library)
        check_send_folder(str(library / "Sync"))


def test_the_same_book_in_the_same_format_is_replaced_in_place(tmp_path, monkeypatch):
    root = _drive(tmp_path, monkeypatch, "system/config")
    book = make_meta_epub(tmp_path / "Story.epub")
    old = _sideload(root, "Books/Story - Author.epub", book)  # its name keeps the PocketBook's position
    report = session.copy_to_reader(book, defaults=Defaults())
    assert "replaced the older copy" in report.text and sorted(p.name for p in old.parent.iterdir()) == [old.name]


def test_sending_to_the_folder_never_ejects_or_deletes(tmp_path, monkeypatch):
    folder = tmp_path / "Sync"
    book = make_meta_epub(tmp_path / "Story.epub")
    old = _sideload(folder, "Story - Author.kepub.epub", book)
    monkeypatch.setattr(sending, "eject", lambda r: pytest.fail("a folder was ejected"))
    d = Defaults(send_folder=str(folder), eject=True)
    reports = session.copy_then_eject([book], True, d)
    assert old.exists() and (folder / "Story - Author.epub").exists()  # EPUB (KEPUB is for Kobos), next to it
    assert len(reports) == 1 and not reports[0].failed and "stays there too" in reports[0].text


def test_one_failed_copy_does_not_stop_the_rest_and_ejects_once(tmp_path, monkeypatch):
    _drive(tmp_path, monkeypatch, "system/config")
    a, c = make_epub(tmp_path / "A.epub", ch1=CH1), make_epub(tmp_path / "C.epub", ch1=CH1)
    ejected = []
    monkeypatch.setattr(sending, "eject", lambda r: (ejected.append(r) or True, "ejected."))
    report = session.send_books([a, tmp_path / "gone.epub", c], find_reader(), False, True, Defaults())
    assert report.text.startswith(f"Copied to DRIVE: {with_format(a)}, {with_format(c)}. Failed: Could not copy gone")
    assert report.text.endswith(" ejected.") and report.level == "warning" and len(ejected) == 1


def test_a_stop_between_copies_leaves_the_reader_connected(tmp_path, monkeypatch):
    _drive(tmp_path, monkeypatch, "system/config")
    books = [make_epub(tmp_path / f"{n}.epub", ch1=CH1) for n in "AB"]
    monkeypatch.setattr(sending, "eject", lambda r: pytest.fail("ejected after a stop"))
    stages = []

    def progress(stage, done, total):
        stages.append(stage)
        if len(stages) == 2:
            raise session.Cancelled

    reports = session.copy_then_eject(books, False, Defaults(eject=True), progress)
    assert len(reports) == 2 and not reports[0].failed
    assert reports[1].text == "Stopped before copying the rest to DRIVE; it was not ejected."
