# Comprehensibility cleanup

## Intent

Make Sift easier to find your way around, and tidy it before 1.0.

## Goals

- `session.py` (969 lines) becomes a package of focused modules.
- `CLAUDE.md` keeps only what matters project-wide.
- `_quotes`, `apply_fixes` and `EpubBook.load` read as named steps.
- The duplicated background jobs and copy loops are written once.

## Non-goals and anti-goals

- No change in behaviour: same fixes, same files written, same messages.
- Not in this work: removing `osa`, moving quote conversion out of `checkers/`, deleting finished
  plans, ignoring `.serena/`, or the other functions over the complexity limits.
- Failure looks like: a fix applied in a different order, a test fake that no longer takes effect
  while its test still passes, or a note lost on the way to the vault.

## Approaches

**`session.py`** (chosen: A)
- A. Package, `__init__` re-exports the public names. Callers don't change; tests that install fakes do.
- B. Package without re-exports. More explicit, many more lines touched.
- C. Move only downloads and sending out. Least churn, the file stays large.

**`CLAUDE.md`** (chosen: B)
- A. A `CLAUDE.md` per folder. Loaded automatically and kept in git.
- B. Move the detail to the vault (`~/Notes/Sift/`). Smallest repo; accepted cost: not in git with
  the code, and read only when someone looks.
- C. One file in `docs/`. The same long list elsewhere.

**Functions and duplicates:** extract steps in the same files and share the loop. Rewriting the
logic would risk changing what gets fixed.

## Design

One or more commits per part, in this order. Branch `v1-prep`, no co-author trailer.

### 1. Duplicates

- `tui/library.py`: `_split_job`, `_join_job` and `_send_job` become one job helper that takes the
  work and the failure message. Each keeps its exact message.
- `session.py`: `send_books` and `copy_then_eject` share one loop over `_send_one`. Each keeps its own
  report wording, eject rule and stop handling (`send_books` stays unstoppable). `send_to_reader`
  sends one book and has no loop, so it stays.

### 2. Dense functions

Split `_quotes` (`checkers/typography.py`), `apply_fixes` (`clean/apply.py`) and `load`
(`epub/book.py`) into helpers in the same file. Order of operations is unchanged. In `apply_fixes`
the order is: expand quote conversion, text edits, strip invisible, sync labels, structural ops,
footnotes, title lines, chapter removal.

### 3. `session/` package

| Module | Holds |
| --- | --- |
| `base.py` | `Cancelled`, `no_progress`, `Progress`, `Level`, `Report`, the option and result dataclasses |
| `scanning.py` | scan, update from a newer download, auto choice, pending page repair, save review |
| `writing.py` | apply and write, change log, summary, write in library |
| `edits.py` | metadata, split and join |
| `downloads.py` | find and bring in downloads |
| `sending.py` | everything that copies to or ejects a reader |
| `batch.py` | batches and `rename_final` |

- Names avoid `scan` and `send`: a submodule of that name would replace the imported function.
- `__init__.py` re-exports only the public names used outside the package, so
  `from sift.session import ...` keeps working.
- Fakes in tests move to the module that looks the name up (`sift.session.sending.eject`). A fake left
  on `session.scan_book` or `session.apply_and_write` would be silently ignored, so check that every
  moved fake is actually called.
- The saved-scan key already covers subfolders (`rglob`), so caching needs no change.
- Update the layout and rules in `CLAUDE.md`, and vault notes that name `session.py`.

### 4. `CLAUDE.md` and the vault

- Stays: what the project is, commands, layout, rules, how to add a checker, verifying, and the traps
  that can bite anywhere (virtual characters, XML parsing, file names and never overwriting, locks,
  markup in Textual labels, adding checks that stay stable on a second scan).
- Moves: single-module detail, into the matching `Architecture/`, `Features/`, `Checkers/` or
  `Development/` note, merged with what is already there.
- Each moved bullet is accounted for: added to a note, or already said there.
- `CLAUDE.md` gets a short index saying which note to read before touching which area.

## Checks

- After each part: `pytest`, `ruff check`, `ruff format --check`, `mypy`.
- Before starting and after parts 2 and 3, on copies of real EPUBs in the scratch folder: compare
  `sift report --context` output, and the files inside `sift clean --auto` output. Originals are
  only read.
- At the end: `nix flake check` if Nix is available.

## Left to the builder

Helper names and signatures, exactly which small helpers go in which session module, and the wording
of the `CLAUDE.md` index.
