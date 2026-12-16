# Subcommands Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the flat ~40-flag command line with one subcommand per kind of run, keeping `sift` and `sift BOOK` as shortcuts and turning removed flags into one-line hints.

**Architecture:** A new `src/sift/cliargs.py` owns the parser: the subcommands, the shortcut that picks `clean` or `library` when no command is given, and the removed-flag hints. `cli.py` keeps the command functions and dispatches on `a.command`; its hand-made mode checks (`MODES`, `NO_BOOK`, `conflicts()`) go away.

**Tech Stack:** Python 3.11+, argparse (no new dependency), pytest.

**Spec:** `docs/superpowers/specs/2026-12-16-subcommands-design.md`

## Global Constraints

- Commands and options exactly as in the spec's table; old flag -> new form as in `OLD_FLAGS` below.
- Hint copy: `{flag} is now: {new form}` on stderr, exit code 2.
- Exit codes: 0 done, 1 failed, 2 wrong usage, decided before any book is read or written.
- No change inside a command: same behaviour, same stdout/stderr text (except messages that name old flags).
- No new dependency; `import sift.cli` must still not load textual or fontTools (`test_command_line_starts_without_loading_the_ui`).
- Every parser and subparser uses `allow_abbrev=False` (my call: `--out` must not silently become `--output`, and abbreviations would tie 1.0 to today's option names).
- My call: `rules` keeps `--lang`, `meta` keeps `-o/--output`, `report` keeps `--update`: today's commands read them.
- CLAUDE.md rules: no em dash characters; comments of at most 3 lines; Linux only.
- Commits: no Claude attribution lines.

## Review Focus

- A book named like a command (`split.epub`, `report.epub`) must clean: only an exact command word is a command. (Task 1)
- `Book.EPUB` and paths with spaces, as the launcher passes them (`sift %f`), must clean. (Task 1)
- Abbreviations of options (`--out` under `clean`, `--report` for `--report-only`) must fail, not guess. (Task 1)
- Removed flags written as `--split=1-5`, or before the book (`sift --split 1-5 book.epub`), or with no book (`sift --themes`), must still get their hint. (Task 1)
- A hinted mistake must write nothing: no `.fixed.epub`, no volumes. (Task 2)

---

### Task 1: The parser, the shortcut and the hints

**Files:**
- Create: `src/sift/cliargs.py`
- Test: `tests/system/cli/test_command_line_shape.py`

**Interfaces:**
- Produces:
  - `COMMANDS: tuple[str, ...] = ("library", "clean", "report", "meta", "chapters", "split", "join", "rules", "fonts", "themes", "cache")`
  - `OLD_FLAGS: dict[str, str]`, exactly:
    `--auto: sift clean --auto BOOK...`, `--report-only: sift report BOOK`, `--context: sift report BOOK --context`,
    `--examples: sift report BOOK --context --examples N`, `--meta: sift meta BOOK`, `--set: sift meta BOOK --set FIELD=VALUE`,
    `--chapters: sift chapters BOOK`, `--split: sift split BOOK RANGES`, `--split-title: sift split BOOK RANGES --title PATTERN`,
    `--join: sift join BOOK BOOK...`, `--join-title: sift join BOOK BOOK... --title TITLE`, `--test-rules: sift rules BOOK`,
    `--fonts: sift fonts PATH...`, `--kobo-fonts: sift fonts --list`, `--themes: sift themes`, `--clear-cache: sift cache clear`,
    `--dir: sift library DIR`, `--forget-dir: sift library --forget`, `--to-kobo: --to-reader`
  - `class Parser(argparse.ArgumentParser)`: `error(self, message: str) -> NoReturn` prints the hint for the first unrecognised argument whose part before `=` is in `OLD_FLAGS`, and exits 2; otherwise `super().error(message)`. Subparsers use the same class.
  - `non_negative(text: str) -> int` (moved from `cli.py` unchanged)
  - `with_command(argv: list[str]) -> list[str]`: `[]` -> `["library"]`; first item in `COMMANDS` or `-h`/`--help`/`--version` -> unchanged; else `["clean", *argv]` if any item ends in `.epub` (any case), else `["library", *argv]`.
  - `build_parser() -> Parser` and `parse(argv: list[str]) -> argparse.Namespace` (= `build_parser().parse_args(with_command(argv))`). `a.command` names the command. `--version` stays on the top-level parser only (`sift 0.5.0`, as today).
  - Namespace fields per command (`cli.py`'s functions already read these names):
    - scan options `SCAN` on `library`, `clean`, `report`: `lang`, `no_spelling`, `grammar`, `lt_remote`, `lt_public`, `lt_spelling`, `ignore_words`, `spell_freq_ignore` (type `non_negative`), `rules`, `no_rules`, `no_cache`
    - `theme` on `library`, `clean`, `meta`
    - `library`: `dir` (positional, optional), `forget_dir` (`--forget`)
    - `clean`: `epub` (positional, one or more), `auto`, `format` (choices epub, kepub), `skip` (append), `to_reader` (`--to-reader`), `output` (`-o/--output`), `update`
    - `report`: `book`, `context`, `examples` (type `non_negative`), `update`
    - `meta`: `book`, `set` (append, `FIELD=VALUE`), `output`
    - `chapters`: `book`
    - `split`: `book`, `split` (positional `RANGES`), `split_title` (`--title`, default `DEFAULT_PATTERN`)
    - `join`: `epub` (positional, one or more), `join_title` (`--title`)
    - `rules`: `book`, `rules`, `lang`
    - `fonts`: `fonts` (positional, zero or more), `kobo_fonts` (`--list`), `to_reader` (`--to-kobo`), `out`, `no_kobo_fix`; `--to-kobo` and `--out` mutually exclusive
    - `cache`: `action` (positional, choices `clear`)
  - Help text: move each option's current help string across, rewording any that name an old flag (`--skip`: "...(sift report BOOK --context shows the names)"; `--theme`: "...(see sift themes...)"). Top-level description: "Scan, review and fix EPUB files. `sift` opens your library, `sift BOOK` cleans a book."

- [ ] **Step 1: Write the failing tests** in `tests/system/cli/test_command_line_shape.py`:

```python
@pytest.mark.parametrize(
    "argv, command",
    [
        ([], "library"),
        (["--theme", "galaxy"], "library"),
        (["--no-spelling"], "library"),
        (["book.epub"], "clean"),
        (["Book.EPUB"], "clean"),
        (["/home/me/My Book.epub"], "clean"),
        (["split.epub"], "clean"),
        (["--no-spelling", "book.epub"], "clean"),
        (["--auto", "a.epub", "b.epub"], "clean"),
        (["split", "book.epub", "every 500"], "split"),
        (["report", "book.epub"], "report"),
    ],
)
def test_with_command_picks_the_command(argv, command):
    assert parse(argv).command == command


def test_namespaces_keep_the_names_cli_reads():
    a = parse(["split", "b.epub", "1-5", "--title", "{title} {n}"])
    assert (a.book, a.split, a.split_title) == ("b.epub", "1-5", "{title} {n}")
    a = parse(["join", "a.epub", "b.epub", "--title", "Road"])
    assert (a.epub, a.join_title) == (["a.epub", "b.epub"], "Road")
    a = parse(["fonts", "--list"])
    assert a.kobo_fonts and a.fonts == []
    a = parse(["library", "--forget"])
    assert a.forget_dir and a.dir is None
    assert parse(["cache", "clear"]).action == "clear"


@pytest.mark.parametrize(
    "argv, hint",
    [
        (["book.epub", "--split", "1-5"], "--split is now: sift split BOOK RANGES"),
        (["--split=1-5", "book.epub"], "--split is now: sift split BOOK RANGES"),
        (["book.epub", "--report-only"], "--report-only is now: sift report BOOK"),
        (["--themes"], "--themes is now: sift themes"),
        (["--dir", "~/Books"], "--dir is now: sift library DIR"),
        (["--join", "a.epub", "b.epub"], "--join is now: sift join BOOK BOOK..."),
        (["a.epub", "--auto", "--to-kobo"], "--to-kobo is now: --to-reader"),
    ],
)
def test_removed_flags_name_their_replacement(argv, hint, capsys):
    with pytest.raises(SystemExit) as stop:
        parse(argv)
    assert stop.value.code == 2 and capsys.readouterr().err.strip().endswith(hint)


def test_flags_that_moved_are_fine_in_their_command():
    assert parse(["meta", "b.epub", "--set", "title=X"]).set == ["title=X"]
    assert parse(["fonts", "f.ttf", "--to-kobo"]).to_reader


@pytest.mark.parametrize("argv", [["b.epub", "--out", "x/"], ["b.epub", "--report"], ["report", "b.epub", "--auto"]])
def test_abbreviations_and_foreign_options_fail(argv):
    with pytest.raises(SystemExit) as stop:
        parse(argv)
    assert stop.value.code == 2
```

- [ ] **Step 2: Run them to see them fail**

Run: `pytest tests/system/cli/test_command_line_shape.py -q`
Expected: FAIL at collection with `ModuleNotFoundError: No module named 'sift.cliargs'`

- [ ] **Step 3: Implement `src/sift/cliargs.py`** with the interfaces above. Use `add_subparsers(dest="command", required=True, parser_class=Parser)`; pass `allow_abbrev=False` to every parser; add the scan options with one helper `_scan_options(p: Parser) -> None`. Import only argparse, `DEFAULT_PATTERN` (`sift.epub.split`), `default_ignore_file` (`sift.common.config`) and `__version__`.

- [ ] **Step 4: Run the tests and the import-speed test**

Run: `pytest tests/system/cli/test_command_line_shape.py tests/system/cli/test_single_file_mode.py::test_command_line_starts_without_loading_the_ui -q && ruff check . && mypy`
Expected: all pass, no lint or type errors

- [ ] **Step 5: Commit**

```bash
git add src/sift/cliargs.py tests/system/cli/test_command_line_shape.py
git commit -m "Subcommands: the parser, the sift BOOK shortcut and hints for removed flags"
```

### Task 2: Switch `cli.main` to the commands

**Files:**
- Modify: `src/sift/cli.py` (remove `MODES`, `NO_BOOK`, `non_negative`, `build_parser`, `conflicts`; rewrite `usage_problem` and `main`; split the report branch out of `clean_one`)
- Modify: `src/sift/session.py` (`ScanOptions.from_args`)
- Modify (old argv -> new, by the table below): `tests/system/cli/test_single_file_mode.py`, `test_unattended_cleaning.py`, `test_update_from_download.py`, `test_feature_commands.py`, `test_joining_books.py`, `tests/system/ui/test_library_cleaning.py`, `tests/system/ui/test_themes.py`, `tests/component/fixing/test_custom_rules.py`, `tests/component/fixing/test_saved_scans.py`, `tests/regression/test_design_audit.py`, `tests/regression/test_audit_findings.py`
- Test: `tests/system/cli/test_command_line_shape.py` (system tests below added to it)

**Interfaces:**
- Consumes: `cliargs.parse`, the namespace fields from Task 1.
- Produces:
  - `main(argv: Optional[list[str]] = None) -> int`: parse, then `usage_problem`, then the `--theme` check (commands with `theme` only; message `Unknown theme "X". Run sift themes to see them all.`), then dispatch on `a.command`.
  - `usage_problem(a: argparse.Namespace) -> str`: today's checks, sorted by command, with these texts:
    - `clean`: several books without `--auto`: "To clean several files at once, add --auto (no review screen)."; `--update` with more than one book or with `--auto` and several books: "--update takes one newer download to clean, like: sift new.epub --update old.fixed.epub"; `--skip`/`--to-reader` without `--auto`: "--skip and --to-reader need --auto."; missing book files and a missing `--update` file: "File not found: ..."
    - `report`: "--examples needs --context."; missing book
    - `split`: blank ranges: '--split needs ranges...' becomes 'sift split needs ranges, like "1-500, 501-" or "every 500"'; missing book
    - `join`: fewer than two books: "sift join needs at least two books, like: sift join part1.epub part2.epub"; missing books
    - `chapters`, `rules`, `meta`: missing book
    - `fonts`: no paths and no `--list`: "sift fonts needs font files, folders or .zip downloads (or --list)."; paths with `--list`: "sift fonts --list takes no font files."
    - `library`: `--forget` with a folder: "--forget takes no folder."; a folder that isn't one: "Not a folder: <path>"
    - every scanning command: a `--rules` file that doesn't exist: "Rules file not found: ..."
  - `report_command(a: argparse.Namespace) -> int` (today's `--report-only` branch of `clean_one`, unchanged output)
  - `library_command(a: argparse.Namespace) -> int` (forget, set folder, then today's `run_library`)
  - `cache_command(a: argparse.Namespace) -> int` (today's `--clear-cache` output)
  - `ScanOptions.from_args` reads a missing field as its default: `getattr(a, f.name, f.default)`.

| Old argv in tests | New argv |
|---|---|
| `[book, ...]` (review) | unchanged (shortcut) |
| `[book, "--report-only", ...]` | `["report", book, ...]` |
| `[books..., "--auto", ...]`, `--update` | unchanged (shortcut); `--to-kobo` -> `--to-reader` |
| `[book, "--meta"]`, `[book, "--set", ...]` | `["meta", book]`, `["meta", book, "--set", ...]` |
| `[book, "--chapters"]` | `["chapters", book]` |
| `[book, "--split", R, "--split-title", T]` | `["split", book, R, "--title", T]` |
| `["--join", a, b]` | `["join", a, b]` |
| `[book, "--test-rules", "--rules", f]` | `["rules", book, "--rules", f]` |
| `["--themes"]`, `["--fonts", ...]`, `["--kobo-fonts"]` | `["themes"]`, `["fonts", ...]`, `["fonts", "--list"]` |
| `cli.build_parser().parse_args([src, ...])` | `cliargs.parse([src, ...])` |

Assertions that change: `test_joining_books.py:36` ("can't be combined") becomes `cli.main(["join", a, b, "--split", "1-5"]) == 2` with "--split is now" in stderr; `test_single_file_mode.py:249` (`--context` without report) expects "--context is now: sift report BOOK --context"; `test_unattended_cleaning.py:53` keeps exit 2 for `[a, "--to-reader"]` without `--auto`.

- [ ] **Step 1: Write the failing system tests** (append to `test_command_line_shape.py`):

```python
def test_a_hinted_mistake_writes_nothing(tmp_path, capsys):
    book = make_chapters_epub(tmp_path / "Road.epub", 6)
    assert cli.main([str(book), "--split", "every 2"]) == 2
    assert "--split is now: sift split BOOK RANGES" in capsys.readouterr().err
    assert sorted(p.name for p in tmp_path.iterdir()) == ["Road.epub"]


def test_shortcut_auto_cleans(tmp_path):
    book = make_epub(tmp_path / "b.epub", ch1=CH1)
    assert cli.main(["--auto", str(book), "--no-spelling"]) == 0 and (tmp_path / "b.fixed.epub").is_file()


def test_library_refuses_a_file_as_folder(tmp_path, capsys):
    f = tmp_path / "x.txt"
    f.write_text("")
    assert cli.main(["library", str(f)]) == 2 and "Not a folder" in capsys.readouterr().err


def test_cache_clear(capsys):
    assert cli.main(["cache", "clear"]) == 0 and capsys.readouterr().out.startswith("Deleted ")


def test_unknown_theme_names_the_themes_command(capsys):
    assert cli.main(["--theme", "nope"]) == 2 and "Run sift themes" in capsys.readouterr().err


def test_several_books_need_auto(tmp_path, capsys):
    a, b = make_epub(tmp_path / "a.epub", ch1=CH1), make_epub(tmp_path / "b.epub", ch1=CH1)
    assert cli.main(["clean", str(a), str(b)]) == 2 and "add --auto" in capsys.readouterr().err
```

- [ ] **Step 2: Run them to see them fail**

Run: `pytest tests/system/cli/test_command_line_shape.py -q`
Expected: the six new tests FAIL (old parser: `--split` runs a split, `library`/`cache` are taken as book paths)

- [ ] **Step 3: Implement** the `cli.py` and `session.py` interfaces above, and update the messages that name old flags (`--auto needs book files...` goes; `test_rules_command`'s docstring and `tui/metadata.py:130`'s docstring say `sift rules BOOK` and `sift meta BOOK`).

- [ ] **Step 4: Convert the tests** in the listed files with the table above.

- [ ] **Step 5: Run everything**

Run: `ruff check . && ruff format --check . && mypy && pytest -n auto -q --cov=sift --cov-branch --cov-fail-under=88`
Expected: all pass, coverage at least 88%

- [ ] **Step 6: Check a real book gives the same report as before**

Run (from a `main` worktree at `$W` and this branch):
`PYTHONPATH=$W/src python -m sift ~/Documents/books/"Lord of the Mysteries 1 - Clown.epub" --report-only --context --no-cache > before.txt; python -m sift report ~/Documents/books/"Lord of the Mysteries 1 - Clown.epub" --context --no-cache > after.txt; diff before.txt after.txt`
Expected: no differences

- [ ] **Step 7: Commit**

```bash
git add -A src tests
git commit -m "Subcommands: sift clean, report, meta, split, join, rules, fonts, themes, cache, library"
```

### Task 3: Docs

**Files:**
- Modify: `README.md` (Quick start: `sift`, `sift book.epub`, `sift report book.epub`, `sift clean --auto *.epub`; add `sift --help` lists the rest)
- Modify: `CLAUDE.md` (Commands block in the new forms; Layout: add `cliargs.py  the command line: subcommands, the sift BOOK shortcut, hints for removed flags`; replace the "The CLI runs one mode per run (`cli.MODES`)..." note with: commands are subparsers in `cliargs.py`, `with_command` picks `clean`/`library`, removed flags hint via `OLD_FLAGS`, usage errors exit 2 before anything is read)
- Modify vault notes that show commands: `~/Notes/Sift/Guide/Using Sift.md`, `Development/Development Workflow.md`, `Development/Security.md`, `Checkers/Adding a Checker.md`, `Features/{Updating from a Newer Download, Metadata Editing, Joining Books, Your Rules, Splitting into Volumes, Unattended Cleaning, Fonts for the Kobo}.md`
- Modify: `~/Notes/Sift/Architecture/Design Decisions.md`: new section "## Subcommands at 1.0" (why: the command line is a promise at 1.0; one command per kind of run replaces hand-made mode checks; `sift` and `sift BOOK` stay for the launcher; removed flags name their replacement instead of working, so there is one spelling)

- [ ] **Step 1: Update the files above.**

- [ ] **Step 2: Check no old form is left**

Run: `grep -rnE "\-\-(report-only|meta|chapters|split-title|join-title|test-rules|kobo-fonts|themes|clear-cache|forget-dir)\b|sift --(split|join|set|fonts|dir|auto)" README.md CLAUDE.md src ~/Notes/Sift | grep -v "cliargs.py"`
Expected: no output

- [ ] **Step 3: Commit** (the vault is outside the repo)

```bash
git add README.md CLAUDE.md
git commit -m "Docs: the command line's subcommands"
```

- [ ] **Step 4: Tell the person** which GitHub wiki pages to update: any page showing `--report-only`, `--auto`, `--split`, `--join`, `--meta`/`--set`, `--fonts`, `--themes`, `--dir` (the wiki is outside the repo).
