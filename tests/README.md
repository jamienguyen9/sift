# Sift test plan

How the tests are organised, what each level proves, and where a new test goes.

Tests are grouped by **level** first, then by **feature**. The top folder is also a pytest marker, set
automatically by `conftest.py`. A test outside these folders stops the run with an error.

| Level | Folder | What it proves | Run it |
| --- | --- | --- | --- |
| Component | `component/` | One part of Sift works on its own, without the command line or screens | `pytest -m component` |
| System | `system/` | The whole app works as a person uses it, from the command line (`cli/`) or the screens (`ui/`) | `pytest -m system` |
| Robustness | `robustness/` | Odd input, interrupted jobs and two windows at once lose nothing | `pytest -m robustness` |
| Security | `security/` | An untrusted book can't read local files or exhaust memory | `pytest -m security` |
| Regression | `regression/` | Bugs found on real books and in audits stay fixed | `pytest -m regression` |

```bash
pytest                                  # everything, under a minute
pytest -n auto                          # everything in parallel (pytest-xdist), about 12 s
pytest -m "not regression"              # one or more levels
pytest tests/component/kobo             # one feature
pytest -k watermark                     # tests matching a name
pytest --collect-only -q                # list every test without running it
```

## Where each feature is tested

| Feature | Component | System | Also see |
| --- | --- | --- | --- |
| Finding text problems | `component/detection/` (one file per family of checks) | `system/ui/test_review_screen.py` | `regression/test_real_books_round_*.py` |
| Applying fixes, writing EPUB and KEPUB | `component/fixing/test_apply_and_write.py`, `test_fix_quality.py` | `system/cli/test_single_file_mode.py` | `regression/test_audit_findings.py` |
| Page-structure repair | `component/fixing/test_page_structure_repair.py` | `system/ui/test_review_screen.py` | |
| Your own rules | `component/fixing/test_custom_rules.py` | `system/cli/test_feature_commands.py`, `system/ui/test_feature_screens.py` | |
| Saved scans | `component/fixing/test_saved_scans.py` | | `regression/test_audit_findings.py` |
| Opening books, loose HTML | `component/book_files/test_opening_books.py`, `test_html_chapters.py` | | `security/test_untrusted_books.py`, `robustness/test_edge_cases.py` |
| Metadata | `component/book_files/test_metadata.py` | `system/cli/test_single_file_mode.py`, `system/ui/test_library_browser.py` | |
| Splitting into volumes | `component/book_files/test_splitting.py` | `system/cli/test_single_file_mode.py`, `system/ui/test_library_browser.py` | |
| Library folder, renaming | `component/library/test_library_files.py`, `test_renaming.py` | `system/ui/test_library_browser.py`, `test_library_cleaning.py` | `robustness/test_two_windows.py` |
| Settings | `component/library/test_settings.py` | `system/ui/test_feature_screens.py` | |
| Unattended cleaning (`--auto`, `b`) | | `system/cli/test_unattended_cleaning.py`, `system/ui/test_library_cleaning.py` | `robustness/test_edge_cases.py` |
| Sending to a Kobo | `component/kobo/test_send_to_kobo.py` | `system/cli/test_unattended_cleaning.py`, `system/ui/test_library_browser.py` | |
| Kobo fonts | `component/kobo/test_kobo_fonts.py` | `system/cli/test_feature_commands.py`, `system/ui/test_feature_screens.py` | |
| Themes, help, layout | | `system/ui/test_themes.py`, `test_usability.py` | |

## Where a new test goes

Take the first answer that fits:

1. Did a real book or an audit find this bug? `regression/`, with the book or audit named in the test.
2. Could a hostile book use it to reach files or memory? `security/`.
3. Is it about odd input, an interrupted job or two windows? `robustness/`.
4. Does it press keys or run `cli.main`? `system/ui/` or `system/cli/`.
5. Otherwise, `component/`, in the file for its feature.

File names say what is covered, and must be unique across all folders: pytest imports them by name.

## Rules every test follows

- **Red herrings:** every new detection rule also tests text that must *not* be flagged. A bad fix is worse
  than a missed one, so these matter as much as the positive case.
- **Isolation:** `conftest.py` points settings and saved scans at a temp folder for every test. Nothing touches
  the real `~/.config` or `~/.cache`.
- **No real devices:** `conftest.py` points `SIFT_KOBO` at an empty temp folder for every test, so a Kobo plugged
  in while the tests run is never seen (it used to get test books). Kobo tests point it at a temp folder containing
  `.kobo/`, and replace `eject`.
- **Same result on every computer:** tests use the built-in KEPUB converter even where kepubify is installed.
  A test marked `needs_kepubify` runs the real tool, and is skipped where it is missing (the Nix check has it).
- **No clock limits, no sleeps:** a speed test compares the odd input with the same text in ordinary paragraphs,
  timed together (`support/timing.py`), so a slow or busy machine can't fail it. A test that must act mid-job
  holds the job with an event (`hold` in `robustness/test_edge_cases.py`) instead of sleeping and hoping.
- **Any order:** pytest-randomly runs the tests in a new order every time (`-p no:randomly` turns it off;
  `--randomly-seed=N` repeats an order). CI fails below 88% line and branch coverage.
- **Test data is built in the test:** `support/samples.py` makes small books, `support/font_samples.py` makes tiny
  fonts, and `support/uihelp.py` drives the screens. No test needs a book or system font on disk.

## What these tests do not cover

Check these by hand before a release:

- **A real Kobo:** how the device opens a file, shows covers, keeps reading positions and handles FAT file names.
- **Full-length books:** the regression samples are short extracts. Compare `--report-only` before and after on
  real books, and run EPUBCheck on the output (see `CLAUDE.md`).
- **Grammar checks:** `component/detection/test_grammar.py` tests result mapping only, not a running LanguageTool.
- **Windows and macOS:** CI runs on Linux, so their mount and eject paths are only tested with stand-ins.
