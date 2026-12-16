# Subcommands for the command line

## Why

The command line becomes a promise at 1.0. Today it is one flat set of about 40 flags, and "Sift does
one thing per run" is enforced by hand (`MODES`, `NO_BOOK`, `conflicts()`, `usage_problem()` in
`cli.py`). Subcommands make each kind of run its own command with only its own options, so most of
those checks disappear and `--help` shows what belongs together.

## Goals

- One command per kind of run, laid out below.
- `sift` (library) and `sift BOOK` (clean) keep working: the desktop launcher runs `sift %f`, and the
  README leads with both.
- A removed flag fails with exit code 2 and one line naming its replacement.

## Non-goals and anti-goals

- No behaviour change inside a command: what `clean`, `split`... do, print and return stays as today.
- No new dependency (no Click or Typer): argparse, as now.
- Not keeping the old flags working, silently or with a warning: two spellings would keep the
  hand-made checks alive.

## Approaches

- **A, chosen:** shortcuts for `sift` and `sift BOOK`; old flags fail with the new form. One code path,
  nobody left guessing.
- B: old flags as silent aliases. Rejected: keeps the conflict checks, defeats the point.
- C: old flags with a warning until 1.1. Rejected: both spellings to carry for a release.
- Library: argparse subparsers (already used). Click/Typer would add a dependency with a security
  floor and a Nix package.

## The commands (agreed)

```
sift                              library, saved folder               (sift)
sift library [DIR] [--forget]     open, or set / forget the folder    (--dir, --forget-dir)
sift BOOK                         shortcut for sift clean BOOK
sift clean BOOK [-o OUT] [--update OLD]      review in the app        (sift BOOK)
sift clean --auto BOOK... [--format] [--skip] [--to-reader] [-o]      (--auto)
sift report BOOK [--context] [--examples N]  print findings, change nothing   (--report-only)
sift meta BOOK [--set FIELD=VALUE ...]       form, or no form with --set      (--meta, --set)
sift chapters BOOK                                                    (--chapters)
sift split BOOK RANGES [--title PATTERN]                              (--split, --split-title)
sift join BOOK BOOK... [--title TITLE]                                (--join, --join-title)
sift rules BOOK                              what rules.toml would change     (--test-rules)
sift fonts PATH... [--to-kobo | --out DIR] [--no-kobo-fix]            (--fonts)
sift fonts --list                            fonts on the Kobo                (--kobo-fonts)
sift themes                                                           (--themes)
sift cache clear                                                      (--clear-cache)
```

- Scan options (`--lang`, `--no-spelling`, `--grammar`, `--lt-remote`, `--lt-public`, `--lt-spelling`,
  `--ignore-words`, `--spell-freq-ignore`, `--rules`, `--no-rules`, `--no-cache`) go on `library`,
  `clean` and `report`; `rules` takes `--rules`.
- `--theme NAME` goes on the commands that open a screen: `library`, `clean`, `meta`.
- `--version` stays at the top level.
- `--to-kobo` is gone from `clean` (only `--to-reader`); `fonts` keeps `--to-kobo`.
- Exit codes stay: 0 done, 1 failed, 2 wrong usage (checked before anything is read or written).
- Checks that remain inside a command stay (e.g. `--update` takes one book; `--skip` needs `--auto`;
  `--examples` needs `--context`).

## Calls left to the builder (marked as mine)

- **The shortcut rule.** When the first argument isn't a command, `-h`, `--help` or `--version`: if any
  argument ends in `.epub` (any case), or the only argument is a file, run `clean`; otherwise run `library`.
  So `sift --no-spelling book.epub` cleans, and `sift --theme galaxy` opens the library. Only `sift library DIR`
  sets the folder: `sift ~/Downloads` is refused (after review: it silently replaced the saved folder).
- **Hints for removed flags** fire only where the flag isn't valid (`--set` is fine under `meta`,
  `--to-kobo` under `fonts`). One way: a parser subclass whose `error()` looks up the unrecognised
  flag in a table of old flag to new form.
- **What to update with it:** the tests calling `main()` (about 45 calls in 11 files), README quick
  start, `CLAUDE.md` (Commands; the `cli.MODES` note), the vault notes that show commands, and a new
  `Design Decisions` entry. The GitHub wiki lives outside the repo: list its pages to update for the
  person instead of editing it.
