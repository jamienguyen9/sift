# CLAUDE.md

Guidance for Claude (and humans) working in this repository.

## What this project is

Sift (command `sift`) scans an EPUB for text problems, shows them grouped in
a Textual terminal UI, applies only what the user selects, and writes a new EPUB or Kobo KEPUB.
`sift book.epub` cleans one file; plain `sift` opens a library browser for a saved folder, where
cleaned books replace the originals and the originals move to `old/`. It can also edit metadata
(`m` in either UI, or `sift meta`), split a book into volumes by chapter
ranges (`v`, `sift split`), join the parts of one story into one book (`j`, `sift join`), bring in your downloads folder (`i`: newer
downloads replace their book, cleaned like last time), copy books to a Kobo or PocketBook and eject it, or to a send folder
(`k`, or a checkbox in the final dialog), clean marked books unattended (`b`, `sift clean --auto`), rename files from metadata (`n`),
install fonts on a Kobo (`f`), apply your own find-and-replace rules from rules.toml (`u`),
take in a proofreading fix list made for one book (`sift text`, `--fixes`), and undo the last
clean of a book (`z`).
Defaults live in settings.json (`s`), and scans are cached. Originals are never modified or
deleted.
The maintainer keeps longer design notes in an Obsidian vault at `~/Notes/Sift/`, outside the repo. If you have
it, read `Sift Home.md`, then `Architecture/The Pipeline.md` and `Architecture/The Text Map.md`, before larger
changes. Without it, this file, the module docstrings and the tests are the guide.

## Commands

```bash
uv sync --all-extras                     # set up from uv.lock (or pip install -e ".[dev,hunspell]", or nix develop)
pytest                                   # all tests (~50 s); pytest tests/component/detection for one area
pytest -n auto                           # the same in parallel (~12 s on 12 cores)
pytest -m system                         # one test level (see tests/README.md)
pytest -k watermark                      # tests matching a name
ruff check . --fix && ruff format .      # lint + format (line length 120)
mypy                                     # type check (src/, settings in pyproject.toml; CI runs it)
sift report book.epub                    # try it on a real book without the UI
sift report book.epub --context          # the same, with examples and each check's name
sift clean --auto book.epub --skip 'repeat:was was' --to-reader # unattended, minus some fixes, then copy
sift clean --auto book.epub --include quotes                    # unattended, plus a fix left unticked
sift library ~/Books                     # library mode on a folder (remembered)
sift meta book.epub --set title="X"      # metadata only, writes book.fixed.epub
sift chapters book.epub                  # how the splitter numbers the chapters
sift split book.epub "every 500"         # volumes next to the book
sift join part1.epub part2.epub          # one book next to the first part (parts unchanged)
sift rules book.epub                     # what your rules.toml would change
sift text book.epub                      # every paragraph with its ID, for a fix list
sift clean --auto book.epub --fixes l.jsonl # apply a proofreading fix list (also sift report, sift BOOK)
SIFT_KOBO=/tmp/fake-kobo sift            # test reader features with a folder containing .kobo/ (or system/config/)
nix flake check                          # build the Nix package (runs the tests), lint, security floors
uv export --locked --all-extras --no-emit-project --format requirements-txt | uvx pip-audit -r /dev/stdin --require-hashes --disable-pip
```

## Layout

```
src/sift/
  cli.py              entry point: runs each command (clean, report, meta, split, join, fonts...)
  cliargs.py          the command line: subcommands, the sift BOOK shortcut, hints for removed flags
  session/            the UI-free steps both modes share. Import from `sift.session`; results are `Report(text, level)`
    base.py           the shared types: Report, ScanOptions, Scanned, Outcome...
    scanning.py       scan, repeat a last clean, unattended picks, save the review's picks
    writing.py        apply + write, rename; save_in_library/save_beside are the only writers of clean logs
    edits.py          metadata, split, join, restore an original
    downloads.py      bring in downloads
    sending.py        copy to the reader or send folder, eject
    batch.py          unattended cleaning of several books
  epub/               the EPUB container
    book.py           EpubBook, ContentDoc, Paragraph, Segment (load + text/node map)
    htmlparse.py      loose-HTML chapters: parse into an XHTML tree, write back as XHTML or HTML
    xmlutil.py        small lxml helpers: tag names, entity cleanup before parsing, removable blocks
    writer.py         write and validate the output ZIP
    kepub.py          KEPUB conversion
    metadata.py       read, check and write metadata in the .opf (EPUB 2 and 3), cover swaps
    split.py          split into volumes: chapter numbers, range parsing, building each volume
    prune.py          remove whole chapter files and fix spine, contents, links (split + duplicates)
    join.py           join parts of one story: order, exact repeats left out, later parts under part{k}/
    obfuscation.py    embedded-font obfuscation keys; split re-keys fonts for each volume's new id
  detect/             running the checkers (above clean/ and checkers/, which never import each other in a circle)
    scan.py           run checkers, group results
    cache.py          saved scans (~/.cache/sift/scans) keyed by book + settings + source code
  clean/              what a finding is, and fixing it
    replay.py         --update / library d: a newer download repeats the last clean's decisions (paragraph hashes)
    issues.py         Finding, Issue, IssueGroup
    apply.py          apply selected issues to the lxml trees
    headings.py       chapter headings and contents labels (title checks and apply.py share them)
    notes.py          translator's notes '(T/N: ...)' (found by boilerplate, made footnotes by apply.py)
    markup.py         optional page-structure repair (offered in the final dialog)
    fixlist.py        proofreading fix lists: paragraph IDs, load the JSON Lines, match entries to the book
    spell.py          dictionaries (pyspellchecker, optional Hunspell)
    rules.py          your rules (rules.toml): parse, match (zero-width tolerant), try, report
  files/              the library folder and saved settings
    library.py        library mode files: list EPUBs (with metadata), sort/search, swap new files in
    identity.py       when two files are the same book (book_key, different_books) and fold()
    history.py        the .changes.json records: what was done to a book, and finding it again after a rename
    locks.py          two windows on one folder: a save lock, and notes on which windows are open
    rename.py         file names from metadata patterns
    settings.py       saved settings (library folder, sort, Defaults) in ~/.config/sift/settings.json
  device/             a connected e-reader, or your send folder
    reader.py         find a reader (Kobo, PocketBook) or the send folder, copy a book to it, eject it
    kobo.py           what only a Kobo has: its `.kobo` marker and the reading database
    koreader.py       KOReader's progress folders ('.sdr': next to the book, docsettings, hashdocsettings)
    fonts.py          font families for the Kobo: read/group, pick 4 styles, instance variable
                      fonts, Kobo fix (kern table from GPOS, KF names), install/list/remove on device
  common/             config.py (Config, config folder, migration), constants.py, errors.py, textutil.py,
                      filenames.py (book_stem, fit, side_file, scratch, unique_path, shown_name: pure names)
  checkers/           one module per family; each checker is a class with @register
                      (checkers/rules.py turns your rules into findings, proofread.py your fix list;
                      usage.py: words used for one another, like laying for lying)
  tui/                library.py (LibraryApp: book browser, runs the whole clean flow in-app),
                      review.py (ReviewScreen), app.py (FixerApp: ReviewScreen alone, one-file mode),
                      progress.py (WorkScreen: background job + progress bar), base.py (SiftApp: what
                      every app shares), help.py (? help, Ctrl+P actions), widgets.py (AppHeader, compact Button),
                      sift.tcss (the shared Posting-style look), theme.py (our themes, themes.toml,
                      colour roles for Rich text), metadata.py, split.py, join.py, downloads.py, send.py, batch.py,
                      rename.py, settings.py, fonts.py, rules.py (editors and dialogs),
                      paths.py (PathScreen, PathSuggester), screens.py (Confirm and other dialogs; EditDialog, the
                      base for dialogs you type in),
                      render.py (labels/previews)
tests/                by test level, then feature (README.md there is the test plan): component/, system/,
                      robustness/, security/, regression/. Each folder is a pytest marker (pytest -m system).
                      Test module names must stay unique. Helpers: conftest.py, support/ (samples.py,
                      font_samples.py, uihelp.py)
assets/             the logo (sift.svg, PNG sizes), the launcher's desktop entry, and screenshots/ (README
                    images; make_screenshots.py redraws them from a made-up library)
flake.nix           Nix package (+ sift-full with grammar), dev shell, overlay, checks
uv.lock             exact, hashed versions for development and CI (regenerate with `uv lock`)
.github/            CI (tests, lint, pip-audit, nix), Dependabot, weekly flake.lock update
```

## Releases

Before tagging `vX.Y.Z`, set `version = "X.Y.Z"` in pyproject.toml (the only copy; the Nix package and
`sift --version` read it), run `uv lock`, commit, and tag that commit.

## Nix

`flake.nix` reads the version from pyproject.toml. When you add a Python dependency, add it to
the matching list in `flake.nix` too (`deps`, `hunspellDeps`, `grammarDeps`, `devDeps`), using
the nixpkgs attribute name (e.g. `pyspellchecker`, `language-tool-python`). New files outside
`src/`, `tests/`, `assets/`, `README.md` and `pyproject.toml` are not part of the Nix build source.
The package installs `assets/` as the launcher icon and desktop entry (`sift-epub`, see `postInstall`).
Flakes only see files tracked by git: `git add` new files before `nix build`.

## Rules for changes

1. **Checkers never edit markup.** They return `Finding`s (offsets into `Paragraph.text`).
   Only `apply.py` changes text, and only `markup.py` changes structure.
2. **When in doubt, report it unselected** (`default=False`). Names, dialect, verse, scene breaks
   and style choices must never change unless the user picks them.
3. **Every new heuristic needs a test**, including a "red herring" that must NOT be flagged.
   Add tricky text to a sample in `tests/support/samples.py`.
4. **No em dash characters anywhere** (code, comments, docs). In code use `EM_DASH`, `EN_DASH`
   and `DASHES` from `sift.textutil`. Write invisible characters as `\u00a0`-style escapes.
5. **Keep comments and docstrings short.** One line where possible, never more than 3; say what
   and why, not how.
6. **Do not slow the scan down.** It handles 5 million words in about 60 s. Cheap tests first,
   and skip work early (see `Spelling.prepare` and `InjectedWatermark.check` for examples).
7. **Never overwrite or delete a user's file.** `writer.output_path` refuses to write over the
   input; library mode moves originals to `old/` with unique names and rolls back on errors.
8. **Tests never touch the real config, cache or Kobo.** `conftest.py` points `XDG_CONFIG_HOME`,
   `XDG_CACHE_HOME` and `SIFT_KOBO` at temp folders, and hides kepubify (`needs_kepubify` tests use it).
   No clock limits or sleeps: compare timings (`tests/support/timing.py`), hold jobs with events.
9. **Every XML parse of book content uses `book.xml_parser()`.** Never call `etree.fromstring`
   or `etree.parse` without it: lxml's defaults have allowed local file reads (CVE-2026-41066).
10. **Dependency minimums are security floors.** The reason is beside each in pyproject.toml: never lower one
    without checking it with pip-audit (more in the vault's `Development/Security.md`).
11. **No hard-coded colours.** CSS uses theme variables (`$accent`, `$error`...); Rich text uses
   `tui.theme.style("sift-removed")` and friends, so every theme (and themes.toml) applies.

## How to add a checker

Subclass `Checker` or `RegexChecker` in the right
`checkers/` module, decorate it with `@register`, give it `id`, `section` and `title`, and add tests.
New modules must be imported in `checkers/__init__.py`.
A checker whose findings need more than `prepare` overrides `restore` (set up after a saved scan) or
`conversions` (a book-wide choice). (More in the vault's `Checkers/Adding a Checker.md`.)

## Things that surprise people

If you have the vault (`~/Notes/Sift/`, not in git), module-level detail is there. Read before touching:

- scan, apply, saved scans: `Architecture/The Pipeline.md`, `Architecture/The Text Map.md`, `Features/Saved Scans.md`
- checkers: `Checkers/Checker Catalog.md`, `Checkers/Spelling.md`, `Features/Your Rules.md`
- speed: `Architecture/Performance.md`
- screens and themes: `Architecture/The TUI.md`
- `session/`, the command line: `Architecture/Two Ways In.md`
- books: `Architecture/HTML Chapters.md`, `Features/` (Splitting into Volumes, Joining Books, Metadata Editing,
  Bringing In Downloads, Updating from a Newer Download)
- devices: `Features/` (Sending to a Kobo, KEPUB Output, Fonts for the Kobo)
- tests, Nix, security: `Development/`

Traps that can bite anywhere:

- `Paragraph.text` contains **virtual characters** (`\n` for `<br>` or nested blocks, `\ufffc` for images). Edits
  that touch them are dropped in `scan.py`; rules match each stretch between them on its own.
- Text written straight into `<body>`, `<section>` and other `CONTAINERS` is a paragraph too.
  `xmlutil.removable` never lets a fix delete `<body>`.
- Parse book content only with `book.parse_xml` / `parse_content` / `get_doc`: they refuse nesting past
  `MAX_DEPTH` with `TooDeep` (an `XMLSyntaxError`).
- Book text goes through `xmlutil.numeric_entities` before parsing; text written into the tree drops
  characters XML can't hold (`textutil.NOT_XML`), or lxml raises ValueError.
- Page titles, contents labels and the package title, authors and language are **meta paragraphs**: only
  `meta_ok` checkers run on them, and `book.paragraphs()` skips them.
- When two findings overlap, the checker with the higher `priority` wins.
- Test `op in issues.TEXT_OPS`, never `== Op.REPLACE`. An unknown op is never guessed: it changes nothing.
- Applying the default fixes and scanning again must find nothing ticked
  (`tests/component/fixing/test_fix_quality.py`).
- Saving in place checks `file_stamp` against the one taken when the book was read.
- File names come from `filenames.scratch()`, `fit()` and `side_file()` (never `path.name + "..."`), and
  moves compare with `filenames.same_file`, never case-insensitively.
- Every change to a library folder runs inside `locks.folder_lock(folder)`.
- A change log is a promise to later versions (`files/history.py`): add fields, never rename or remove them.
- In the library every job that reads or writes books runs in a `WorkScreen`, so no key can start a second one.
- `session/` never imports Textual: jobs report through `Progress`, results come back as `Report`s (show
  `severity=report.level`). `WorkScreen` dismisses itself when its worker succeeds, never from the thread.
- In the UI name books with `shown_name(path)` or `with_format(path)`, never `path.name`.
- Labels, table cells, checkboxes and border titles read markup: wrap book, file or user text in
  `rich.text.Text(...)`.
- Footers must fit 80 columns. Every app subclasses `SiftApp`, whose CSS outranks a widget's `DEFAULT_CSS`.

## Verifying on real books

Test changes on real EPUBs, not only the unit tests:

```bash
sift report book.epub > before.txt          # on main
sift report book.epub > after.txt           # on your branch
diff before.txt after.txt
java -jar epubcheck.jar book.fixed.epub      # output must not add EPUBCheck errors
```
