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
install fonts on a Kobo (`f`), and apply your own find-and-replace rules from rules.toml (`u`).
Defaults live in settings.json (`s`), and scans are cached. Originals are never modified or
deleted.
Read the design notes in the Obsidian vault at `~/Notes/Sift/` (outside the repo) before larger
changes: start at `Sift Home.md`, then `Architecture/The Pipeline.md` and `Architecture/The Text Map.md`.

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
sift library ~/Books                     # library mode on a folder (remembered)
sift meta book.epub --set title="X"      # metadata only, writes book.fixed.epub
sift chapters book.epub                  # how the splitter numbers the chapters
sift split book.epub "every 500"         # volumes next to the book
sift join part1.epub part2.epub          # one book next to the first part (parts unchanged)
sift rules book.epub                     # what your rules.toml would change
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
    writing.py        apply + write, the change log, rename
    edits.py          metadata, split, join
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
  clean/              finding and fixing text problems
    replay.py         --update / library d: a newer download repeats the last clean's decisions (paragraph hashes)
    issues.py         Finding, Issue, IssueGroup
    scan.py           run checkers, group results
    apply.py          apply selected issues to the lxml trees
    headings.py       chapter headings and contents labels (title checks and apply.py share them)
    notes.py          translator's notes '(T/N: ...)' (found by boilerplate, made footnotes by apply.py)
    markup.py         optional page-structure repair (offered in the final dialog)
    spell.py          dictionaries (pyspellchecker, optional Hunspell)
    rules.py          your rules (rules.toml): parse, match (zero-width tolerant), try, report
    cache.py          saved scans (~/.cache/sift/scans) keyed by book + settings + source code
  files/              the library folder and saved settings
    library.py        library mode files: list EPUBs (with metadata), sort/search (accent-folded via fold()), swap new files in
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
                      (checkers/rules.py turns your rules into findings)
  tui/                library.py (LibraryApp: book browser, runs the whole clean flow in-app),
                      review.py (ReviewScreen), app.py (FixerApp: ReviewScreen alone, one-file mode),
                      progress.py (WorkScreen: background job + progress bar), base.py (SiftApp: what
                      every app shares), help.py (? help, Ctrl+P actions), widgets.py (AppHeader, compact Button),
                      sift.tcss (the shared Posting-style look), theme.py (our themes, themes.toml,
                      colour roles for Rich text), metadata.py, split.py, join.py, downloads.py, send.py, batch.py,
                      rename.py, settings.py, fonts.py, rules.py (editors and dialogs),
                      paths.py (PathScreen, PathSuggester), screens.py (Confirm and other dialogs),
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
10. **Dependency minimums are security floors.** Read `~/Notes/Sift/Development/Security.md` before changing one.
11. **No hard-coded colours.** CSS uses theme variables (`$accent`, `$error`...); Rich text uses
   `tui.theme.style("sift-removed")` and friends, so every theme (and themes.toml) applies.

## How to add a checker

See `~/Notes/Sift/Checkers/Adding a Checker.md`. Short version: subclass `Checker` or `RegexChecker` in the right
`checkers/` module, decorate it with `@register`, give it `id`, `section` and `title`, and add tests.
New modules must be imported in `checkers/__init__.py`.

## Things that surprise people

- `Paragraph.text` contains **virtual characters** (`\n` for `<br>` or nested blocks, `\ufffc` for
  images). Edits that touch them are dropped in `scan.py`; `rules.matches` takes `para.virtual` and
  matches each stretch between them on its own, so `sift rules` counts what the scan offers.
- Text written straight into `<body>`, `<section>` and other `CONTAINERS` is a paragraph too (its
  blocks are virtual breaks). `xmlutil.removable` never lets a fix delete `<body>`.
- Book XML is parsed with `book.parse_xml` / `parse_content`, which refuse nesting deeper than
  `MAX_DEPTH` with `TooDeep` (an `XMLSyntaxError`): `collect` and the KEPUB converter recurse.
  `peek_metadata` reads at most `MAX_PACKAGE` bytes per file: listing a folder must not blow up.
- When two findings overlap, the checker with the higher `priority` wins (watermarks beat spelling).
- Page titles and table-of-contents labels are **meta paragraphs**. Only checkers with
  `meta_ok = True` run on them, and `book.paragraphs()` skips them.
- Structural ops (`remove_block`, `merge_next`, `strip_invisible`) run after all text edits.
- `issues.TEXT_OPS` are the ops whose edit is `text[start:end]` -> replacement: `REPLACE`, `RETITLE` (a
  heading takes its title line, which goes after the edits) and `FOOTNOTE` (the cut becomes `apply.NOTE_MARK`,
  then `add_footnotes` puts a numbered link there). Test `op in TEXT_OPS`, never `== Op.REPLACE`.
- `Finding.op` is an `issues.Op` (a StrEnum, so saved scans still load). `scan()` turns an unknown op
  into a checker warning, and `apply_fixes` skips an op it has no handler for: it never guesses a delete.
- The spelling checker learns from the whole book in `prepare()` before checking anything.
- Library mode is one app. Enter pushes `WorkScreen(scan_book)`, then `ReviewScreen`, then
  `WorkScreen(write_in_library)`; `b` runs `session.run_batch` the same way. Jobs report through a
  `Progress` callback `(stage, done, total)`, so session/ never imports Textual. A `WorkScreen`
  dismisses itself when its worker succeeds, never from inside the thread.
- Every flow both front ends offer (clean, metadata, split, sending, batch) lives in `session/`; screens
  and `cli.py` only ask and show. Unattended cleans pick fixes with `session.auto_choice` (default ticks
  minus skip patterns) and copy to the reader with `session.copy_then_eject`, in `sift clean --auto` and library batches.
  Session functions return `Report`s: show `report.text` with
  `severity=report.level`, never decide severity from the wording. They take `Defaults` as an argument
  (the library passes its own copy; `None` reads settings.json), and `device/` never reads settings.
- Each kind of run is a subcommand (`cliargs.py`); `with_command` makes `sift BOOK` mean `sift clean BOOK` and
  plain `sift` mean `sift library`. Flags removed at 1.0 fail with their replacement (`OLD_FLAGS`). Usage
  errors exit 2 before anything is read or written (`cli.usage_problem`, or argparse itself).
  Progress bars and notes go to stderr, the report to stdout, so `sift report BOOK > report.txt` diffs clean.
- `SiftApp.notify` keeps every message in `app.history`; `l` shows them again (toasts vanish).
- Footers must fit 80 columns: `sift.tcss` gives `Footer` no scrollbar (one row of scrollbar hid every
  key), so a footer too wide is cut off at the right. Hide secondary keys with `show=False`.
- Use `tui.widgets.Checkbox`, not Textual's: it draws its X only when ticked (Textual's only changes colour).
- Every app subclasses `SiftApp` (tui/base.py), which loads `sift.tcss`. App CSS outranks a
  widget's `DEFAULT_CSS`, so screen-specific rules go in the screen's `DEFAULT_CSS` with a screen
  or id selector. Boxes use `classes="section"` with a `border_title`; dialogs use
  `classes="modal-body"`.
- Keys hidden from the footer (`show=False`) still show in `?` help and Ctrl+P, which list each
  screen's own bindings. Give two keys for one action the same description so they share a line.
- Library actions are switched off while another screen is on top (`check_action`), because modal
  screens are not the only thing on the stack any more.
- In the UI, name books with `library.shown_name(path)` ("Book") or `with_format(path)`
  ("Book · KEPUB"), never `path.name`: Kobo needs the `.kepub.epub` file name, but people
  shouldn't have to read it. The command line still prints real file names.
- Labels, table cells, checkboxes and border titles read markup, so a title like
  "[Bonus] Chapter [/b]" can vanish or crash the app. Wrap any book, file or user text in
  `rich.text.Text(...)`. `SiftApp.notify` always turns markup off; the CLI escapes progress labels.
- `WorkScreen(..., can_stop=True)` lets Esc stop a job: its progress callback raises
  `session.Cancelled`. Only pass it for jobs where every progress call is a safe stopping point
  (scans, batches). Quitting (`SiftApp.action_quit`) stops such a job first and refuses while a
  save, split, Kobo copy or font install runs.
- Applying the default fixes and scanning again must find nothing ticked (`tests/component/fixing/test_fix_quality.py`).
  Things that keep that true: `scan.py` drops a space a fix would add just before junk that is
  cut to the paragraph end; `apply._sync_labels` resets contents labels to their (fixed) chapter
  titles; the edge-whitespace checks look through zero-width characters.
- Zero-width stripping goes through `textutil.strip_zero_width`, which keeps joiners inside emoji.
- Checks match on `Paragraph.visible` (stray zero-width characters left out) and map offsets back with
  `textutil.span_back`, or a fingerprinted chapter hides fixes until a second scan. `RegexChecker` does
  it for you (`fix()` reads `m.string`); `sees_hidden = True` opts out.
- Watermarks are found on `textutil.detection_view`, a lookalike skeleton (`ɳ`, `ø`, `σ`, `૦` read as
  Latin). Its character classes are built as ranges: 1,000 single characters past U+FFFF made `re`
  search 300 times slower.
- `quote_space` owns the space inside a quote that opens or closes the paragraph; `quotes` only curls
  that mark. Two checks fixing one space showed up as "overlapping edit skipped" in the change log.
- `MarkupFix.el` is the element a page-structure problem sits on; `session.pending_markup` leaves out
  problems inside paragraphs or chapters the picked fixes delete (the count shown in the Apply dialog).
- Book text goes through `xmlutil.numeric_entities` before parsing: named HTML entities become
  numeric, stray "&" and unknown entities become `&amp;` (CDATA and comments are left alone).
  Text written into the tree (typed fixes, rule replacements, metadata) drops characters XML
  can't hold (`textutil.NOT_XML`), or lxml raises ValueError.
- A chapter that isn't XML is read by `htmlparse.parse_html` into an XHTML-namespaced tree
  (`ContentDoc.html`), so every checker sees the same kind of tree. Get trees with
  `book.parse_content` / `get_doc`, never your own parse. `entry_bytes` writes a changed HTML
  chapter as HTML only if the manifest says `text/html`; `use_xhtml()` (KEPUB, page repair)
  switches those to XHTML.
- File names: temp files come from `filenames.scratch()` (short, random), derived names from
  `filenames.fit()` / `side_file()`, which keep them under 255 bytes. Never build a name as
  `path.name + "..."` (a long CJK title overflows). `final_name` only shortens a name that
  doesn't fit, and a shortened one never displaces another file.
- Moves and renames check `filenames.same_file`, never compare names case-insensitively: on Linux
  `story.epub` and `Story.epub` are two books.
- Every change to a library folder (swap in, split, rename, Kobo copy) runs inside
  `locks.folder_lock(folder)`: an OS file lock in ~/.cache/sift/locks, re-entrant per thread,
  so two Sift windows take turns. Check-then-move code (`unique_path`, and `swap_in`, which also
  reports the file it displaced) must sit inside it. `locks.register`/`others` tell a window
  when another has the folder open.
- Change logs carry `"seen"` (one string of 12-hex paragraph hashes) and a `"para"` hash per change, taken
  from the text as scanned: `replay` decides a finding in a seen paragraph as last time (exact match, else
  the typed text) and sets `Issue.default`; `Scanned.replayed` holds those ids, `sections` only new findings.
- Saving in place checks `session.file_stamp` against the one taken when the book was read, so
  a book changed by another program meanwhile is never overwritten.
- `settings.save_settings` returns a message instead of raising: a read-only config folder
  must not crash the app. Show the message where a save was asked for (Settings, theme).
- `list_books` saves each book's metadata in ~/.cache/sift/library, checked against size and mtime:
  opening every ZIP took about 4 ms per book on each start. Damaged saved rows are read again.
- Libraries over `BIG_LIBRARY` books redraw the list after typing or resizing pauses: a full
  DataTable rebuild of 3000 rows takes about half a second.
- Metadata edits only touch the fields in `BookMeta`. Everything else in the .opf (identifiers,
  contributors, sources) is left alone. `apply_metadata` returns `[]` when nothing changed, and
  then nothing is written.
- Changing the title or language also updates `toc.ncx` (`docTitle`, `xml:lang`); EPUBCheck
  complains if they disagree.
- The package title, authors and the toc.ncx title are meta paragraphs too, with `role`
  'title' or 'author' (and 'lang' for the language). That is how `checkers/chapters.py` fixes
  them with ordinary findings.
- `remove_doc` findings (duplicate chapters, ad pages) and the book-wide `convert_quotes` finding
  need the book: `apply_fixes(issues, book)`. `convert_quotes` becomes one edit per quote only
  then (`StraightQuotes.conversions`); quotes inside another chosen edit are left to it, or curled
  inside its replacement when that keeps the text before them.
- A group's key is also its label. Code that needs the word (ignoring a spelling) must use
  `spelling.ignore_form(issue.original)`, never the key.
- Saved scans store (doc, paragraph index, finding) rows and are rebuilt against the freshly
  loaded book. The key includes a hash of every .py file in the package, so any code change
  means a fresh scan; the ignore list is applied when loading instead of being in the key.
- Tests also point `XDG_CACHE_HOME` at a temp folder.
- `fonts.py` silences fontTools' logger: its warnings would draw over the TUI.
- Font tests build tiny fonts with fontTools (`tests/support/font_samples.py`): CI has no system fonts.
- Every app calls `setup_theme(self)` first thing in `on_mount`. It registers Sift's and
  your themes, applies the saved one and subscribes to theme changes (which are saved, and
  call `restyle()` on the app and every open screen that has one, so coloured labels are
  redrawn). The theme applied at startup, or a fallback for a missing one, is never saved.
- Our five themes are Posting's (galaxy is the default); `theme._posting()` fills in the
  variables Posting sets.
- The nixpkgs overlay attribute is `sift-epub`, because nixpkgs already has an unrelated `sift`.
- `flake.nix` reads minimum versions from pyproject.toml for its `security-floors` check; a
  nixpkgs that lags behind a fix gets a `securityUpdates` entry (see the urllib3 one).
- An element removed from an lxml tree still answers `getroottree()` with its old document: test
  `root in el.iterancestors()` to know whether it is still in the page (`apply.add_footnotes` does).
- The nav page goes in every volume (`EpubBook.nav_href`), even when the spine lists it after the last chapter.
- `i` (bring in downloads): `session.find_downloads` matches by `files.library.book_key` (title, real authors,
  series place; no author means a new book), then looks for a clean log in `old/` (stories split into volumes).
  `update_from`'s same-story check ignores headings: every web novel has a 'Chapter 1'.
- Joining copies each later part's whole ZIP tree under `<OPF dir>/part{k}/`, so its links and styles work
  untouched; only the package, toc.ncx and nav are built anew. Its covers stay (before its chapters, with a
  contents entry); its other front matter and exact repeats (`join.chapter_key`) go through `remove_documents`.
- Splitting works on whole files: a volume never cuts a file in half. `build_volume` starts from
  `EpubBook.clone()`, which copies the file's original bytes, not unsaved edits.
- The library runs splits and Kobo copies in a background thread (`run_worker(thread=True)`),
  and `self.busy` blocks other actions until they finish. UI updates go through `call_from_thread`.
- Don't name methods on Textual classes like Textual's private ones (`_ready` broke the app once).
- Rules are loaded into `Config.rules` by `session.scan_book`; their settings are part of the saved-scan
  key. `rules.matches` matches on the text with zero-width characters removed and maps offsets back,
  so a rule edit and the `strip_invisible` finding on the same paragraph both apply (`scan.py` only
  lets `remove_block` drop a `strip_invisible`).
- Removing a whole block goes through `xmlutil.removable()`: blocks with an id or with nested
  paragraphs (`<div>credit<p>story</p></div>`) are reported as notes, never deleted.
- Never search `text[:i]` for each match (quadratic on one-paragraph chapters): use
  `textutil.before()` / `in_url()`, or `rx.match(text, pos)`.
- Damaged ZIPs raise many error types; `book.ZIP_ERRORS` lists them and `EpubBook` turns them
  into `EpubError`. The scan cache is best effort: its errors never stop a scan.
- `SpellBackend.create` reuses one backend per language for the whole run (batches, tests).
- The review tree redraws only the toggled branch (`refresh_labels(node)`).
- `reader.send` replaces a copy with the same file name in place, unless `different_books` says its
  metadata disagrees (then the new book gets its own name). A copy with another name but the same
  title, real authors and series place (`same_book`) is overwritten in place if it has the same format;
  in the other format it is deleted only when `reading_started` returns False (KOReader has no '.sdr' for
  it and the Kobo database says unread). PocketBooks and the send folder answer None (can't tell), so
  such copies stay; `send` returns them as the third value. A source already there is never touched. New books go in the `folder` argument, named by `pattern` (session passes
  `kobo_folder` and `rename_pattern` from your Defaults).
- Where books go: `session.find_send_target` gives a connected reader (Kobos first), else the send folder,
  which must exist and never overlap the library (sending replaces files by name). Only `Reader.removable`
  targets are ejected, and only `kind == KOBO` gets KEPUB conversion. `find_kobo` is for fonts only.
  Settings field names (`send_to_kobo`, `kobo_folder`) kept their old names so saved settings still load.
- `make_kepub` passes `--no-add-dummy-titlepage` when the first spine file is a cover or title page:
  kepubify only looks at linear files, so a `linear="no"` cover got a blank page in front of it. It also
  sets `<meta name="cover">` to the image first, or kepubify marks an item with `id="cover"` as the cover.
- `NameVariants.prepare` leaves the book's word counts in `spelling._counted` and `SwappedLetters` (registered
  right after it) takes them, so the 5-million-word count runs once. Anything else falls back to counting itself.
- Spelling words that make a known word with a neighbour ('dr eam') are listed with no suggestion and
  never ticked: books break words up on purpose. `was was` is ticked only after a one-word subject ('It was was').
- We use our own `AppHeader` instead of Textual's `Header`, which joins title and sub_title with
  an em dash.

## Verifying on real books

Test changes on real EPUBs, not only the unit tests:

```bash
sift report book.epub > before.txt          # on main
sift report book.epub > after.txt           # on your branch
diff before.txt after.txt
java -jar epubcheck.jar book.fixed.epub      # output must not add EPUBCheck errors
```
