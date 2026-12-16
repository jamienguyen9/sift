# Comprehensibility Cleanup Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make Sift easier to find your way around, with no change in behaviour.

**Architecture:** Share the duplicated loops, split three dense functions in place, turn `session.py`
into a package that re-exports its public names, then move single-module notes from `CLAUDE.md` to
the Obsidian vault.

**Tech Stack:** Python, Textual, lxml, pytest, ruff, mypy.

**Spec:** `docs/superpowers/specs/2026-12-16-comprehensibility-cleanup-design.md`

## Global Constraints

- No change in behaviour: same fixes, same files written, same messages.
- No em dash characters anywhere. Comments and docstrings: one line where possible, never more than 3.
- Branch `v1-prep`. No co-author or attribution trailer on commits. Stage files by name (`.serena/` and
  the author-notes spec stay untracked).
- Out of scope: `osa`, moving quote conversion out of `checkers/`, finished plans, `.gitignore`,
  other complex functions.
- "Check" below means all of: `pytest -n auto`, `ruff check .`, `ruff format --check .`, `mypy`. All pass.
- `$S` is the session scratch folder. Real books are only read; all work is on copies.

## Review Focus

- A background split, join or copy raises: the library shows the same message and is not left "busy" (Task 1).
- One book fails to copy among several: the rest still go, and the reader is ejected once (Task 1).
- A stop between copies: the reader stays connected and the report says so (Task 1).
- A test fake left pointing at the old place: the test passes while testing nothing (Task 3).
- A vault note already says something different from a moved bullet: the note ends up with one, correct
  version, checked against the code (Task 4).

---

### Task 1: Write the duplicates once

**Files:**
- Modify: `src/sift/session.py`, `src/sift/tui/library.py`
- Test: `tests/component/kobo/test_other_readers.py`, `tests/system/ui/test_library_browser.py`
- Create (scratch only): `$S/compare.sh`

**Interfaces:**
- Produces: `session._send_each(paths: list[Path], target: Reader, as_kepub: bool, d: Defaults,
  progress: Progress = no_progress) -> Iterator[tuple[Optional[Copied], Report]]`;
  `LibraryApp._run_job(work: Callable[[], Report], failed: str) -> None`.

- [ ] **Step 1: Record the baseline, before any code change.** Write `$S/compare.sh`, taking an output
  folder. Pick 3 to 5 EPUBs from the `library` folder in `~/.config/sift/settings.json` (include the
  largest) and copy them to `$S/books/`. With `XDG_CONFIG_HOME`, `XDG_CACHE_HOME` and `SIFT_KOBO`
  pointed into `$S`, for each book: `sift report --context --no-cache BOOK > OUT/name.report 2> OUT/name.err`,
  then `sift clean --auto --no-cache` on a fresh copy, then write `OUT/name.files`: a sorted list of
  `entry-name sha256` for every entry of the output ZIP, with any `dcterms:modified` value blanked first.
  Run `bash $S/compare.sh $S/before`, and again into `$S/before2`.
  Expected: `diff -r $S/before $S/before2` is empty. If not, blank the differing timestamp or id in the script.

- [ ] **Step 2: Pin the current behaviour.** Add to `test_other_readers.py` (`with_format` from
  `sift.common.filenames`):

```python
def test_one_failed_copy_does_not_stop_the_rest_and_ejects_once(tmp_path, monkeypatch):
    _drive(tmp_path, monkeypatch, "system/config")
    a, c = make_epub(tmp_path / "A.epub", ch1=CH1), make_epub(tmp_path / "C.epub", ch1=CH1)
    ejected = []
    monkeypatch.setattr(session, "eject", lambda r: (ejected.append(r) or True, "ejected."))
    report = session.send_books([a, tmp_path / "gone.epub", c], find_reader(), False, True, Defaults())
    assert report.text.startswith(f"Copied to DRIVE: {with_format(a)}, {with_format(c)}. Failed: Could not copy gone")
    assert report.text.endswith(" ejected.") and report.level == "warning" and len(ejected) == 1


def test_a_stop_between_copies_leaves_the_reader_connected(tmp_path, monkeypatch):
    _drive(tmp_path, monkeypatch, "system/config")
    books = [make_epub(tmp_path / f"{n}.epub", ch1=CH1) for n in "AB"]
    monkeypatch.setattr(session, "eject", lambda r: pytest.fail("ejected after a stop"))
    stages = []

    def progress(stage, done, total):
        stages.append(stage)
        if len(stages) == 2:
            raise session.Cancelled

    reports = session.copy_then_eject(books, False, Defaults(eject=True), progress)
    assert len(reports) == 2 and not reports[0].failed
    assert reports[1].text == "Stopped before copying the rest to DRIVE; it was not ejected."
```

  Add to `test_library_browser.py` (`SimpleNamespace` from `types`, `messages` from `uihelp`):

```python
@pytest.mark.parametrize(
    "fake, start, expected",
    [
        ("split_in_library", "split", "Split failed, nothing was changed: ValueError('boom')"),
        ("join_in_library", "join", "Join failed, nothing was changed: ValueError('boom')"),
        ("send_books", "send", "Copying to Kobo stopped: ValueError('boom')"),
    ],
)
async def test_a_job_that_raises_is_reported_and_frees_the_library(tmp_path, monkeypatch, fake, start, expected):
    def boom(*args):
        raise ValueError("boom")

    monkeypatch.setattr(f"sift.tui.library.{fake}", boom)
    lib = make_meta_library(tmp_path)
    book = next(lib.glob("*.epub"))
    app = LibraryApp(lib)
    async with app.run_test(size=(150, 30)) as pilot:
        await pilot.pause()
        if start == "split":
            app._start_split(book, None, None, SimpleNamespace(volumes=[], pattern=""), (0, 0))
        elif start == "join":
            app._start_join(SimpleNamespace(parts=[]), "T", {})
        else:
            app._start_send([book], SimpleNamespace(name="Kobo"), SimpleNamespace(as_kepub=False, eject=False))
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert expected in messages(app) and not app.busy
        await pilot.press("q")
```

- [ ] **Step 3: Run the new tests on the unchanged code.**
  Run: `pytest tests/component/kobo/test_other_readers.py tests/system/ui/test_library_browser.py`
  Expected: PASS (they describe today's behaviour). A failure means the test is wrong: fix the test.

- [ ] **Step 4: Add `_run_job`** in `library.py`. It runs `work` in the `jobs` thread worker, turns any
  exception into `Report(f"{failed}: {e!r}", "error")`, and hands the report to `_job_done`. Delete
  `_split_job`, `_join_job`, `_send_job`; `busy` and the "Writing/Joining/Copying..." notices stay in the
  `_start_*` methods. The `failed` strings are the text before the colon in the test above.

- [ ] **Step 5: Add `_send_each`** and use it in `send_books` and `copy_then_eject`. It calls
  `progress(f"Copying {shown_name(path)} to {target.name}", 0, 0)` before each `_send_one`, and lets
  `Cancelled` out to the caller. Report wording and eject rules stay where they are.

- [ ] **Step 6: Check.**

- [ ] **Step 7: Commit** the two source files and two test files: `Cleanup: one job helper and one copy loop`

### Task 2: Split the three dense functions

**Files:**
- Modify: `src/sift/checkers/typography.py` (`StraightQuotes`), `src/sift/clean/apply.py`, `src/sift/epub/book.py` (`EpubBook`)

**Interfaces:** private helpers in the same file; public signatures unchanged.

- [ ] **Step 1: `_quotes`.** It keeps the loop and the final `if plain: yield`. Extract:
  `_after_digit(t: str, i: int, c: str, nxt: str) -> tuple[str, str]` (replacement, key);
  `_spaced_double(t: str, i: int, doubles: int, total: int, bulk: bool) -> Optional[Finding]`
  (None when the isolated mark is not listed);
  `_single(t: str, i: int, nxt: str, at_open: bool, edge: bool, bulk: bool) -> Finding | tuple[str, str] | None`
  (a Finding to yield, or replacement and key, or nothing: a dropped h when not listed).

- [ ] **Step 2: `apply_fixes`.** Keep the order. Extract:
  `_partition(issues) -> tuple[dict[int, tuple[Paragraph, list[Issue]]], list[Issue]]` (text edits by
  paragraph, structural; holds the footnote-versus-removal rule);
  `_strip_invisible(strips: list[Issue], applied: list[Issue]) -> None`;
  `_remove_title_lines(applied: list[Issue], skipped: list[str]) -> None`;
  `_remove_chapters(docs: list[Issue], book: Optional[EpubBook], applied: list[Issue], skipped: list[str]) -> None`.
  `apply_fixes` then reads: partition, expand quotes, text edits, strip invisible, sync labels,
  structural, footnotes, title lines, chapters.

- [ ] **Step 3: `load`.** Extract:
  `_load_chapter(href: str, lang: str) -> bool` (True if read as loose HTML; appends the doc or the error);
  `_note_loose_html(as_html: list[str]) -> None`; `_add_package_fields() -> None`; `_load_toc(lang: str) -> None`.
  `tick()` stays in `load`, once per spine entry, skipped ones included. The order of `errors` entries
  is unchanged, and the "None of the content documents could be parsed" raise stays in `load`.

- [ ] **Step 4: Verify.** Check. Then `ruff check --select C901,PLR0912,PLR0915 src/sift/clean/apply.py
  src/sift/epub/book.py src/sift/checkers/typography.py`: none of `_quotes`, `apply_fixes`, `load` or
  their new helpers is listed. Then `bash $S/compare.sh $S/after2 && diff -r $S/before $S/after2`: empty.

- [ ] **Step 5: Commit** the three files: `Cleanup: named steps in quotes, apply and book loading`

### Task 3: Make `session` a package

**Files:**
- Delete: `src/sift/session.py`
- Create: `src/sift/session/{__init__,base,scanning,writing,edits,downloads,sending,batch}.py`
- Modify: the tests that install fakes (table below), `CLAUDE.md` (layout and rules)

**Interfaces:**
- Produces: every name that `src/` or `tests/` imports from `sift.session` or reads as `session.X`
  stays available there, listed in `__all__`. Fakes are not: `eject`, `send`, `scan`, `move_to`.

| Module | Holds | Imports from |
| --- | --- | --- |
| `base` | `Choice`, `Progress`, `Level`, `Cancelled`, `no_progress`, `Report`, `ScanOptions`, `Scanned`, `ReviewResult`, `Outcome`, `BatchRequest` | none |
| `scanning` | `CHECKING`, `scan_book`, `cleaned`, `find_log`, `update_from`, `skipped_ids`, `auto_choice`, `pending_markup`, `save_review` | base |
| `sending` | `find_send_target` through `send_books` | base |
| `writing` | `apply_and_write`, `backup`, `log_path`, `write_change_log`, `write_log`, `summary`, `write_in_library`, `rename_final` | base, sending |
| `edits` | `save_metadata_in_library`, `split_in_library`, `joined_name`, `join_details`, `join_books`, `join_in_library` | base, writing |
| `downloads` | download constants, `Download`, `BringRequest`, `downloads_folder`, `find_downloads`, `bring_in` and their helpers | base, scanning, writing |
| `batch` | `run_batch`, `_batch_one` | base, scanning, writing, sending |

`rename_final` lives in `writing`, not `batch`: `write_in_library` uses it, and `batch` imports `writing`.

- [ ] **Step 1: Move the code** by the table. Bodies are unchanged; only imports differ. No module
  imports from `sift.session` itself.

- [ ] **Step 2: Repoint the fakes.** Patch where the name is looked up:

| Fake | New target |
| --- | --- |
| `eject` (all sites, including the `"sift.session.eject"` strings) | `sift.session.sending` |
| `send` | `sift.session.sending` |
| `scan` | `sift.session.scanning` |
| `move_to`, `cleaned`, `apply_and_write` in `test_bringing_in.py` and `test_finding_downloads.py` | `sift.session.downloads` |
| `apply_and_write` in `test_edge_cases.py` | `sift.session.batch` |
| `write_change_log` in `test_design_audit.py` | `sift.session.edits` |
| `scan_book` in `test_audit_findings.py` | unchanged: `cli.py` reads `session.scan_book` |

- [ ] **Step 3: Check.**

- [ ] **Step 4: Prove each fake still takes effect.** For every `setattr` in the table, temporarily
  make the fake `raise AssertionError("fake reached")` (or, for fakes that must never be called, point
  the test at a case that would call it) and run that test. Expected: it fails, or for the
  metadata, batch and download tests that catch exceptions, the message or count assertion fails.
  Restore. `git diff tests` shows only the target changes.

- [ ] **Step 5: Verify outputs.** `bash $S/compare.sh $S/after3 && diff -r $S/before $S/after3`: empty.

- [ ] **Step 6: Update `CLAUDE.md`:** the layout entry becomes `session/` with one line per module;
  `session.py` mentions become `session/`.

- [ ] **Step 7: Commit** (`git add src/sift/session src/sift/session.py tests CLAUDE.md`):
  `Cleanup: session.py becomes a package`

### Task 4: Move single-module notes to the vault

**Files:**
- Modify: `CLAUDE.md`, notes under `~/Notes/Sift/` (not in git)

- [ ] **Step 1: Back up and list.** `cp -r ~/Notes/Sift $S/vault-before`. Write `$S/bullets.md`: one
  line per bullet in "Things that surprise people", to be marked `kept`, `added: <note>` or
  `already: <note>`.

- [ ] **Step 2: Keep these in `CLAUDE.md`** (tighten wording only): virtual characters; body text
  paragraphs and `removable`; parsing with `book.parse_content` / `xml_parser` and `TooDeep`;
  `numeric_entities` and `NOT_XML`; `TEXT_OPS`; unknown ops are never guessed; meta paragraphs;
  overlapping findings and `priority`; fixes must be stable on a second scan; `file_stamp` before saving;
  file names (`scratch`, `fit`, `same_file`); `folder_lock`; `shown_name` in the UI; `Text(...)` around
  user text; 80-column footers and the `SiftApp`/CSS rules; `WorkScreen` and `session` never importing
  Textual; adding to `flake.nix` if not already in its Nix section.

- [ ] **Step 3: Move every other bullet** into the note for its area, under a fitting heading, merged
  with what is there. Where a note and a bullet disagree, the code decides.

| Area | Note |
| --- | --- |
| scan, apply, structural ops, saved scans | `Architecture/The Pipeline.md`, `Features/Saved Scans.md` |
| `Paragraph.visible`, zero-width mapping | `Architecture/The Text Map.md` |
| watermarks, quotes, spelling, word counts | `Checkers/Checker Catalog.md`, `Checkers/Spelling.md` |
| speed rules (no `text[:i]`, list redraw, caches) | `Architecture/Performance.md` |
| Textual and theme details | `Architecture/The TUI.md` |
| subcommands, both modes, reports | `Architecture/Two Ways In.md` |
| sending, KEPUB, fonts | `Features/Sending to a Kobo.md`, `Features/KEPUB Output.md`, `Features/Fonts for the Kobo.md` |
| split, join, metadata, downloads, update, rules | the matching `Features/` note |
| tests | `Development/Writing Tests.md` |
| damaged ZIPs, security floors | `Development/Security.md` |

- [ ] **Step 4: Add the index** in `CLAUDE.md` above the kept bullets: "Read before touching:" and one
  line per area naming its note.

- [ ] **Step 5: Update `session.py` mentions** in the vault (`Sift Home.md`, `Architecture/The Pipeline.md`,
  `Architecture/Data Model.md`, which names `session/base.py` for `Scanned` and `ReviewResult`).

- [ ] **Step 6: Verify.** Every line of `$S/bullets.md` is marked. For each `added`/`already`, grep the
  note for the bullet's key identifier and find it. `diff -r $S/vault-before ~/Notes/Sift` shows no note
  losing content. `grep -rn "session\.py" ~/Notes/Sift CLAUDE.md` finds nothing. Check, then
  `nix flake check`: passes.

- [ ] **Step 7: Commit** `CLAUDE.md` only: `CLAUDE.md: keep project-wide traps, point to the vault`
