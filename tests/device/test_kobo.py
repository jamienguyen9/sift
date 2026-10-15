"""Finding a Kobo, copying books to it, and ejecting it (no real device needed)."""

from __future__ import annotations

import subprocess
import zipfile
from pathlib import Path

import pytest

from samples import CH1, make_epub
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
    dest, replaced = send(book, device, as_kepub=True)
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
    dest, replaced = send(book, device, as_kepub=False)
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
