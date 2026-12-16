"""Two Sift windows on one library: saves take turns, nothing is lost, and each window is told."""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap
import threading
from pathlib import Path

import pytest

from samples import CH1, make_epub, make_meta_epub
from sift.files.library import BookChanged, file_stamp, write_in_place
from sift.files.locks import FolderBusy, folder_lock, others, register, unregister
from uihelp import messages

TESTS = Path(__file__).resolve().parents[1]
SRC = str(TESTS.parent / "src")


def other_process(code: str) -> subprocess.Popen:
    """Run code in a separate Python (another Sift window), with the same cache folder."""
    path = [
        SRC,
        str(TESTS / "support"),
        *(p for p in sys.path if p),
    ]  # keep our dependencies (Nix finds them via the path)
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(path)}
    return subprocess.Popen(
        [sys.executable, "-c", textwrap.dedent(code)], env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
    )


def test_another_process_waits_for_the_lock(tmp_path):
    holder = other_process(
        f"""
        import sys
        from pathlib import Path
        from sift.files.locks import folder_lock
        with folder_lock(Path({str(tmp_path)!r})):
            print("locked", flush=True)
            sys.stdin.readline()  # holds the lock until the test says so
        """
    )
    assert holder.stdout.readline().strip() == "locked"
    with pytest.raises(FolderBusy):
        with folder_lock(tmp_path, wait=0.2):
            pass
    got = threading.Event()

    def take_turn():
        with folder_lock(tmp_path, wait=30):
            got.set()

    waiter = threading.Thread(target=take_turn)
    waiter.start()
    assert not got.wait(0.3)  # still the other window's turn (a lock never hands over early)
    holder.stdin.write("done\n")
    holder.stdin.close()
    assert got.wait(30)  # gets its turn once the other window is done
    waiter.join(timeout=5)
    holder.wait(timeout=10)


def test_lock_is_reentrant_but_other_threads_wait(tmp_path):
    tries = []

    def other_thread() -> None:
        try:
            with folder_lock(tmp_path, wait=0):
                tries.append("got it")
        except FolderBusy:
            tries.append("busy")

    def try_from_another_thread() -> None:
        t = threading.Thread(target=other_thread)
        t.start()
        t.join(timeout=5)

    with folder_lock(tmp_path):
        with folder_lock(tmp_path):  # e.g. clean, then rename, in one save
            try_from_another_thread()
        try_from_another_thread()  # still held by the outer turn
    try_from_another_thread()
    assert tries == ["busy", "busy", "got it"]


def test_two_processes_renaming_to_the_same_name_lose_nothing(tmp_path):
    lib = tmp_path / "Books"
    lib.mkdir()
    for k in range(4):
        make_meta_epub(tmp_path / f"src{k}.epub")
        (lib / f"book{k}.epub").write_bytes((tmp_path / f"src{k}.epub").read_bytes())
    code = f"""
        import time
        from pathlib import Path
        from sift.files import rename
        real = rename.unique_path

        def slow(path):  # widen the gap between "is this name free?" and taking it
            found = real(path)
            time.sleep(0.4)
            return found

        rename.unique_path = slow
        lib = Path({str(lib)!r})
        for k in KS:
            rename.rename_book(lib / f"book{{k}}.epub", "{{title}}")  # every book has the same title
    """
    procs = [other_process(code.replace("KS", repr(ks))) for ks in ([0, 2], [1, 3])]
    for p in procs:
        assert p.wait(timeout=60) == 0
    assert len(list(lib.glob("*.epub"))) == 4  # "Long Road.epub", "Long Road (2).epub"... none overwritten


def test_a_save_after_the_other_window_saved_is_refused(tmp_path):
    book = make_epub(tmp_path / "Story.epub", ch1=CH1)
    stamp = file_stamp(book)
    os.utime(book, ns=(stamp[1] + 10**9, stamp[1] + 10**9))  # the other window saved it meanwhile
    with pytest.raises(BookChanged):
        write_in_place(book, "epub", lambda out: out.write_bytes(b"new"), expect=stamp)
    assert not (tmp_path / "old").exists() and book.read_bytes() != b"new"


def test_windows_know_about_each_other(tmp_path):
    lib = tmp_path / "Books"
    lib.mkdir()
    other = other_process(
        f"""
        import sys
        from pathlib import Path
        from sift.files.locks import register
        register(Path({str(lib)!r}))
        print("open", flush=True)
        sys.stdin.readline()  # stays open until the test kills it
        """
    )
    assert other.stdout.readline().strip() == "open"
    mine = register(lib)
    assert others(lib, mine) == 1 and others(tmp_path, mine) == 0
    other.kill()
    other.wait()
    assert others(lib, mine) == 0  # a window that is gone no longer counts
    unregister(mine)


async def test_library_says_when_another_window_has_the_folder(tmp_path):
    from sift.tui.library import LibraryApp

    lib = tmp_path / "Books"
    lib.mkdir()
    make_epub(lib / "Story.epub", ch1=CH1)
    first = LibraryApp(lib)
    async with first.run_test(size=(120, 36)) as pilot:
        await pilot.pause()
        assert not any("another window" in m for m in messages(first))
        second = LibraryApp(lib)
        async with second.run_test(size=(120, 36)) as pilot2:
            await pilot2.pause()
            assert any("also open on this folder in another window" in m for m in messages(second))


def test_cleaning_from_two_processes_at_once(tmp_path):
    lib = tmp_path / "Books"
    lib.mkdir()
    for name in ("A.epub", "B.epub", "C.epub", "D.epub"):
        make_epub(lib / name, ch1=CH1)
    code = f"""
        from pathlib import Path
        from sift.session import BatchRequest, ScanOptions, run_batch
        lib = Path({str(lib)!r})
        print(run_batch(BatchRequest([lib / n for n in NAMES], "epub", False, False, False), ScanOptions())[0])
    """
    procs = [other_process(code.replace("NAMES", repr(n))) for n in (["A.epub", "B.epub"], ["C.epub", "D.epub"])]
    outs = [p.communicate(timeout=120)[0] for p in procs]
    assert all("2 cleaned" in o for o in outs), outs
    assert sorted(p.name for p in (lib / "old").glob("*.epub")) == ["A.epub", "B.epub", "C.epub", "D.epub"]
