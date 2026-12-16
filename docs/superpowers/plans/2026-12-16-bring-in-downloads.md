# Bring In Downloads Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `i` in the library lists the EPUBs in your downloads folder as updates, stories found in `old/`, or new books, and cleans the ticked ones into the library unattended.

**Architecture:** `session.find_downloads` sorts the folder into `Download` rows (matching by `files.library.book_key`); `tui/downloads.py` shows them; `session.bring_in` cleans the ticked rows like a batch (`scan_book`, `auto_choice`, `write_in_place`), repeating last decisions through `ScanOptions.update`.

**Tech Stack:** Python 3.13, Textual, lxml, pytest.

**Spec:** docs/superpowers/specs/2026-12-16-bring-in-downloads-design.md

## Global Constraints

- All CLAUDE.md rules; in particular: no em dash characters; short comments; flows live in `session.py`; library changes inside `locks.folder_lock`; UI names via `shown_name` / `with_format` wrapped in `rich.text.Text`; footer fits 80 columns (`i` is `show=False`); never overwrite or delete a user's file.
- Nothing happens until you press `i`; the reader is never touched; no command-line flag.
- Updates keep the format of the book they replace; new books use the dialog's EPUB / KEPUB button.
- A download that fails stays in the downloads folder; a library book changed after listing is not replaced.
- The next `i` or `d` on a book must find this clean's change log (`session.find_log`).
- Commits carry no Claude attribution lines (user's rule).

## Review Focus

1. A download whose metadata has no real author (`book_key` None): it is a new book, never an update. (Task 2)
2. A library book changed after the dialog opened: not replaced, its download stays. (Task 3)
3. Names already taken in the library or `old/`: unique names, nothing overwritten. (Task 3)
4. A zero-byte or half-written `.epub`: listed as skipped, never moved. (Task 2)
5. Esc during the run: books not yet written keep their downloads in the downloads folder. (Task 3)

---

### Task 1: The downloads folder setting

**Files:**
- Modify: `src/sift/files/settings.py` (Defaults), `src/sift/tui/settings.py`, `src/sift/session.py`
- Test: `tests/component/library/test_settings.py`

**Interfaces:**
- Produces: `Defaults.downloads_folder: str = ""`; `session.downloads_folder(d: Defaults) -> Path` (expanded setting, else `Path.home() / "Downloads"`); `tui.settings.check_downloads_folder(text: str) -> str` (ValueError when not an absolute folder, or the library folder or inside it).

- [ ] **Step 1: Write the failing tests**

```python
def test_downloads_folder_defaults_to_home_downloads(tmp_path):
    assert session.downloads_folder(Defaults()) == Path.home() / "Downloads"
    assert session.downloads_folder(Defaults(downloads_folder=str(tmp_path))) == tmp_path


def test_downloads_folder_stays_out_of_the_library(tmp_path):
    lib = tmp_path / "Books"
    (lib / "in").mkdir(parents=True)
    set_library(lib)
    assert check_downloads_folder("") == ""
    assert check_downloads_folder(str(tmp_path)) == str(tmp_path)  # the library inside it is fine
    for bad in (lib, lib / "in", tmp_path / "missing"):
        with pytest.raises(ValueError):
            check_downloads_folder(str(bad))
```

- [ ] **Step 2: Run, expect FAIL** (`.venv/bin/pytest tests/component/library/test_settings.py -q`: AttributeError / ImportError)
- [ ] **Step 3: Implement.** Settings row "Downloads folder" under "Send folder", placeholder `empty = ~/Downloads`, saved through `check_downloads_folder` the way `send-folder` is.
- [ ] **Step 4: Run, expect PASS;** then `.venv/bin/pytest -n auto -q` green.
- [ ] **Step 5: Commit** `Downloads: a downloads folder setting`

### Task 2: Sorting the downloads folder

**Files:**
- Modify: `src/sift/files/library.py` (`book_key` moved here from `device/reader._book_key`, with `PLACEHOLDER_TITLES`), `src/sift/device/reader.py` (imports them), `src/sift/session.py`, `tests/support/samples.py` (`make_toc_epub(..., title="T", author="")`)
- Test: `tests/component/library/test_finding_downloads.py`

**Interfaces:**
- Produces:

```python
UPDATE, FROM_OLD, NEW, SKIP = "update", "from_old", "new", "skip"

@dataclass
class Download:
    path: Path                         # the file in the downloads folder
    kind: str                          # UPDATE, FROM_OLD, NEW or SKIP (SKIP rows can't be ticked)
    note: str                          # shown in the dialog
    target: Optional[Path] = None      # UPDATE: the library book it replaces; FROM_OLD: the change log in old/
    log: Optional[Path] = None         # UPDATE: that book's last clean log (None: default fixes)
    stamp: tuple[int, int] = (0, 0)    # UPDATE: the library book's file_stamp when listed
    ticked: bool = True

def find_downloads(folder: Path, library: Path, books: list[BookFile]) -> list[Download]
```

- Rules: files directly in `folder` ending `.epub` (case-folded), not hidden. `peek_metadata` None or not a ZIP: SKIP, note `doesn't open as an EPUB (still downloading?)`. Key None: NEW. One library book with the key: UPDATE, note `replaces {shown_name}` (plus ` (no earlier clean to repeat)` when `find_log` is None). Two or more: SKIP, `matches {n} books; use d on the right one`. Else the newest cleaned log in `library/old/` whose original (log name minus `.changes.json`) has the key: FROM_OLD, note `new; cleaned like {shown_name(original)} last time`. Else NEW, `new book`. Several downloads with one key: the newest (mtime) ticked, the rest `older download of the same book`, unticked. Order: UPDATE, FROM_OLD, NEW, SKIP, then by shown name. `folder` equal to or inside `library`: ValueError.

- [ ] **Step 1: Write the failing tests** (`make_toc_epub(..., title="Long Road", author="Jane Doe")` books; the first clean via `session.run_batch`):
  - `test_a_newer_download_of_a_library_book_is_an_update` (kind, target, log found, stamp)
  - `test_a_story_only_in_old_comes_in_cleaned_like_last_time` (library holds only "Long Road 1: X" with series "Long Road" #1; old/ holds the whole book and its log: FROM_OLD, target is that log)
  - `test_red_herrings_are_new_books`: same title by another author; a download with no author; a volume title vs the whole book
  - `test_broken_and_half_written_files_are_skipped` (zero bytes, junk bytes; `.part` file not listed at all)
  - `test_older_downloads_of_one_book_come_unticked`
  - `test_a_download_matching_two_books_is_skipped`
  - `test_the_library_is_never_its_own_downloads_folder`
- [ ] **Step 2: Run, expect FAIL** (`.venv/bin/pytest tests/component/library/test_finding_downloads.py -q`: ImportError)
- [ ] **Step 3: Implement** `book_key` move (reader behaviour unchanged: `pytest tests/component/kobo -q` green) and `find_downloads`.
- [ ] **Step 4: Run, expect PASS;** full suite green.
- [ ] **Step 5: Commit** `Downloads: sort the folder into updates, stories in old/ and new books`

### Task 3: Bringing them in

**Files:**
- Modify: `src/sift/files/library.py`, `src/sift/session.py`
- Test: `tests/component/library/test_bringing_in.py`

**Interfaces:**
- Consumes: Task 2's `Download`, kinds.
- Produces:

```python
def move_to(src: Path, folder: Path) -> Path   # files.library: inside folder_lock(folder), unique name, mkdir

@dataclass
class BringRequest:
    downloads: list[Download]   # the ticked rows (never SKIP)
    fmt: str                    # "epub" or "kepub", for FROM_OLD and NEW
    repair: bool
    rename: bool

def bring_in(req: BringRequest, library: Path, opts: ScanOptions, progress: Progress = no_progress,
             defaults: Optional[Defaults] = None) -> tuple[str, list[str]]   # (summary, one line per book)
```

- Per row, progress labels `Book {k} of {n}: {name}\n{stage}` as in `run_batch`; one failing row never stops the rest (same catch-all); `Cancelled` stops with `Stopped: N left untouched.`
  - **UPDATE**: `scan_book(row.path, replace(opts, update=str(row.target) if row.log else None))`; `fmt = fmt_of(row.target)`; choice from `auto_choice(s, fmt, req.repair, [])`, or `(set(), fmt, False)` when None (the newer text still replaces the book); `progress("Writing")`; `write_in_place(row.target, fmt, ..., expect=row.stamp)`; `write_log(side_file(archived, ".changes.json"), outcome)`; then `move_to(row.path, library / OLD_DIR)`.
  - **FROM_OLD / NEW**: scan the download where it is (update = `row.target` for FROM_OLD); `progress("Writing")`; `move_to(row.path, library)`; no choice: line `nothing to fix`, the moved book stays; else `write_in_place(moved, req.fmt, ..., expect=file_stamp(moved))` and its log. A write failure moves the book back with `move_to(moved, folder)`.
  - Then `rename_final` when `req.rename` and a pattern is set.
  - Lines: `OK      {with_format(final)}: {summary(outcome)}` plus `        replaced the older copy (moved to old/)` for updates; `FAILED  {name}: {why}. It is still in {folder name}.`
  - Summary: `Downloads done: 2 updated, 1 new, 1 failed.` (counts `updated`, `new`, `unchanged`, `failed`, `stopped`, zero ones left out).

- [ ] **Step 1: Write the failing tests**
  - `test_an_update_replaces_the_book_and_repeats_the_last_clean` (only new text gets default fixes; old copy and download in old/; download folder empty)
  - `test_bringing_in_a_story_twice_finds_this_cleans_log` (second `find_downloads` + `bring_in` round repeats decisions: `Repeated` note via `find_log`)
  - `test_a_story_from_old_comes_in_as_a_new_book_cleaned_like_last_time`
  - `test_a_new_book_is_cleaned_with_the_default_fixes_in_the_chosen_format`
  - `test_a_download_that_shares_no_text_fails_and_stays` (wrong story with a matching title)
  - `test_a_library_book_changed_meanwhile_is_not_replaced` (stamp mismatch; download stays)
  - `test_taken_names_get_unique_ones` (a book of the download's name already in the library and in old/)
  - `test_stopping_leaves_the_rest_in_downloads` (progress raises `Cancelled` on the second book)
- [ ] **Step 2: Run, expect FAIL** (ImportError)
- [ ] **Step 3: Implement** `move_to`, `BringRequest`, `bring_in`.
- [ ] **Step 4: Run, expect PASS;** full suite green.
- [ ] **Step 5: Commit** `Downloads: bring them into the library, cleaned`

### Task 4: `i` in the library

**Files:**
- Create: `src/sift/tui/downloads.py`
- Modify: `src/sift/tui/library.py` (binding, `LIBRARY_ACTIONS`, GUIDE line, action), `src/sift/tui/help.py` only if keys are listed there by hand
- Test: `tests/system/ui/test_downloads_screen.py`

**Interfaces:**
- Consumes: `find_downloads`, `BringRequest`, `bring_in`, `downloads_folder`.
- Produces: `DownloadsScreen(rows: list[Download], defaults: Defaults)`, a `ModalScreen[Optional[BringRequest]]`: one `tui.widgets.Checkbox` per row that can be ticked (label `Text(f"{shown_name(path)}  {note}")`), SKIP rows as muted labels, "Also repair page structure", "Rename: pattern" when set, `format_buttons(d, "Bring in as EPUB", "Bring in as KEPUB")` with the note "Updates keep their book's format.", Esc cancels; pressing a format button with nothing ticked notifies and stays open.
- `Binding("i", "bring_in", "Downloads", show=False, tooltip="bring in the books in your downloads folder")`. `action_bring_in`: busy check; folder missing: error note naming it and Settings (s); ValueError from `find_downloads`: error note; no rows: `No EPUBs in {home_short(folder)}.`; else the dialog, then `WorkScreen(..., can_stop=True)` and a done handler like `_batch_done` (refresh, `ReportScreen`).

- [ ] **Step 1: Write the failing test** `test_i_brings_in_downloads`: library with a cleaned "Long Road" and a downloads folder (via `Defaults.downloads_folder`) holding a newer "Long Road", a new book and a junk file; press `i`; the dialog lists 3 rows, the junk one not tickable; untick the new book; click `#epub`; after the job the list holds the updated book only, the new book's download is still in downloads, the update's download is in `old/`. Plus `test_i_with_an_empty_downloads_folder_says_so`.
- [ ] **Step 2: Run, expect FAIL**
- [ ] **Step 3: Implement**
- [ ] **Step 4: Run, expect PASS;** full suite, ruff, mypy green.
- [ ] **Step 5: Commit** `Downloads: i in the library brings them in`

### Task 5: Docs and a real-book check

**Files:** `CLAUDE.md` (intro sentence, a surprise line: matching by `book_key`, FROM_OLD reads logs in `old/`), `README.md` (one phrase), vault `~/Notes/Sift/Features/Bringing In Downloads.md` + a link in `Sift Home.md`.

- [ ] **Step 1:** Real books in the scratchpad (never the real library): a copy of the library with `old/`; downloads = a copy of `old/The Author's POV.epub` (UPDATE of the KEPUB) and `old/Lord of the Mysteries.epub` (FROM_OLD); run `find_downloads` + `bring_in` from a script. Expect: kinds as named, the POV result stays KEPUB, `Repeated` notes, EPUBCheck adds no errors over the inputs.
- [ ] **Step 2:** Docs; `ruff check . && ruff format --check src tests && mypy && pytest -n auto -q` green.
- [ ] **Step 3: Commit** `Downloads: docs`
