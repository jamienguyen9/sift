<p align="center">
  <img src="assets/sift.svg" alt="Sift logo: a purple S on a book cover, ending in a bookmark ribbon" width="160">
</p>

# Sift

Sift finds and fixes text problems in EPUB ebooks. It shows everything it found in a terminal
app, you choose which fixes to apply, and it saves a clean copy as an EPUB or as a Kobo KEPUB.
It was built for real-world books, especially web novels saved from websites, which tend to
collect site watermarks, stray spaces and broken chapter titles.

Sift can also edit a book's metadata, split a very long book into volumes or join the parts of one
story into one book, bring in your downloads folder (newer downloads are cleaned the way you cleaned
the book last time), copy books to a Kobo e-reader, and install fonts on the Kobo with their kerning fixed for KEPUB books.

Sift keeps your original file. When you clean a single book, the cleaned copy is saved next to
it under a new name. When you clean a book in library mode, the cleaned copy takes the book's
place and the original moves into an `old/` folder, so you can always go back to it.

Fixes change the words and spaces of a book. The HTML tags that lay out each page stay as they
were. If a book's tags are themselves broken, you can choose a separate page-structure repair
as the last step.

![The review screen: problems found in a scraped web novel, grouped by section, with a preview of the highlighted fix](assets/screenshots/review.svg)

## What it fixes

- **Scraper junk:** site watermarks (even ones disguised with lookalike letters), footers repeated
  on every chapter, translator credits, and invisible fingerprinting characters. Translator's
  notes become footnotes.
- **Whitespace and typography:** stray and doubled spaces, empty paragraphs, repeated words,
  ellipses, dashes, and straight quotes made curly.
- **Conversion leftovers:** words broken by line-end hyphens, garbled characters, OCR mix-ups
  (`lsland` for `Island`), and paragraphs split mid-sentence.
- **Titles and chapters:** website names in the title, unknown authors, doubled or mismatched
  chapter titles (also repeated as a bare number line), duplicate chapters and gaps in the numbering.
- **Spelling and grammar:** spelling checked offline, after learning the book's own names; grammar
  with LanguageTool, if you install it. "Laying" used for "lying" is caught without it.
- **Page structure and your own rules:** an optional repair of broken HTML, and find-and-replace
  rules for the sites you read from.

Names, dialect, verse and scene breaks are never changed unless you tick them. The wiki's
[What Sift Fixes](https://github.com/jamienguyen9/sift/wiki/What-Sift-Fixes) page has the details.

## Install

Sift runs on Linux and needs Python 3.11 or newer. macOS and Windows are not supported yet.

```bash
git clone https://github.com/jamienguyen9/sift.git
uv tool install "./sift[hunspell]"      # or: pipx install "./sift[hunspell]"
```

With Nix: `nix run github:jamienguyen9/sift`. The wiki's
[Installing Sift](https://github.com/jamienguyen9/sift/wiki/Installing-Sift) page covers the extras (grammar checks, kepubify), the
Nix package and NixOS overlay, and the unrelated `sift` grep tool.

## Quick start

```bash
sift                          # open your library (asks for the folder the first time)
sift book.epub                # review and clean one book; writes book.fixed.epub
sift report book.epub         # see what it finds, change nothing
sift clean --auto *.epub      # clean several books with the safe fixes, no review
sift --help                   # the other commands: meta, split, join, fonts, rules...
```

In the library, press Enter on a book to scan it, tick the fixes you want, and press Ctrl+A to
save. The cleaned book takes the original's place, and the original moves to `old/`. To go back,
highlight the book and press `z`. Press `?` on any screen for its keys, or Ctrl+P to search for
any action.

![The library: twelve books with their title, author, series, format, size, date and whether they were cleaned](assets/screenshots/library.svg)

## Proofreading fix lists

A proofreader, human or AI, can read a book and hand Sift a list of fixes to review:

```bash
sift text book.epub > book.txt                   # one paragraph per line: ID, tab, text
sift book.epub --fixes fixes.jsonl               # review the list with everything else
sift clean --auto book.epub --fixes fixes.jsonl  # apply the sure ones without review
```

The list has one JSON object per line. The IDs come from `sift text` of the same book:

```json
{"id": "31:1a2b3c4d5e6f", "find": "had slew", "replace": "had slain", "kind": "wrong tense", "sure": true}
{"id": "58:0f1e2d3c4b5a", "kind": "join", "sure": true}
{"id": "90:a1b2c3d4e5f6", "kind": "remove", "sure": false}
```

- Give one entry per changed word. One edit over several words loses the bold or italics between them.
- `find` must occur exactly once in its paragraph. Include enough neighbouring words to make it so.
- `join` joins the paragraph to the next one. It shows as a note to do by hand when no `<p>` with text
  comes right after it (a heading, a scene break or loose text in between, or a blank paragraph).
- `remove` deletes the paragraph. It shows as a note to do by hand when the paragraph holds an image or
  several lines, or carries an `id` that a link may point to.
- Only `"sure": true` starts ticked. `kind` is the label it is grouped under.
- Sift counts the lines it could not use and shows why for the first five: bad JSON, an unknown ID,
  text not found or found twice, text running across a line break or image, a `replace` that is the same
  as `find` or holds control characters, or text already changed by one of your rules. Sure entries left
  to do by hand are counted the same way.
- A join that would take in a paragraph being removed, or a title line that moves into its heading, is
  skipped. The change log says so, and `sift clean` prints how many changes it skipped.
- With `--update`, pass the list again. A corrected list replaces what the old one wrote; what you typed
  yourself or left out last time stays as you decided.

## Documentation

The **[wiki](https://github.com/jamienguyen9/sift/wiki)** explains every feature:

- **Cleaning:** [the library](https://github.com/jamienguyen9/sift/wiki/The-Library), [one book](https://github.com/jamienguyen9/sift/wiki/Cleaning-One-Book),
  [the review screen](https://github.com/jamienguyen9/sift/wiki/The-Review-Screen), [your rules](https://github.com/jamienguyen9/sift/wiki/Your-Rules),
  [unattended cleaning](https://github.com/jamienguyen9/sift/wiki/Cleaning-Books-Unattended),
  [updating from a newer download](https://github.com/jamienguyen9/sift/wiki/Updating-From-a-Newer-Download)
- **Tidying a library:** [metadata](https://github.com/jamienguyen9/sift/wiki/Editing-Metadata), [renaming](https://github.com/jamienguyen9/sift/wiki/Renaming-Files),
  [splitting into volumes](https://github.com/jamienguyen9/sift/wiki/Splitting-Into-Volumes)
- **Your Kobo:** [sending books](https://github.com/jamienguyen9/sift/wiki/Sending-to-a-Kobo), [fonts](https://github.com/jamienguyen9/sift/wiki/Fonts-for-Your-Kobo)
- **Reference:** [map of the app](https://github.com/jamienguyen9/sift/wiki/Map-of-the-App),
  [settings and themes](https://github.com/jamienguyen9/sift/wiki/Settings-and-Themes),
  [command-line options](https://github.com/jamienguyen9/sift/wiki/Command-Line-Reference)

## Development

```bash
uv sync --all-extras          # exact versions from uv.lock
uv run pytest -n auto         # the tests (tests/README.md is the test plan)
uv run ruff check . && uv run ruff format . && uv run mypy
```

[CLAUDE.md](CLAUDE.md) describes the module layout and the rules for changes. The wiki's
[How Sift Works](https://github.com/jamienguyen9/sift/wiki/How-Sift-Works) page explains the pipeline and how to add a check, and
[Security](https://github.com/jamienguyen9/sift/wiki/Security) covers untrusted books and dependency floors.

## Credits

The look of the app (rounded titled boxes that light up when focused, one-line controls, slim
scrollbars) and the five default themes come from [Posting](https://posting.sh) by Darren
Burns: galaxy and aurora from Posting (Apache 2.0), lantern, midnight-ember and neon-reef from
its [Terma](https://github.com/darrenburns/terma) themes (MIT). The interface is built with
[Textual](https://textual.textualize.io).
