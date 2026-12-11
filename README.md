<p align="center">
  <img src="assets/sift.svg" alt="Sift logo: a purple S on a book cover, ending in a bookmark ribbon" width="160">
</p>

# Sift

Find and fix text problems in EPUB files, review every change in a terminal UI, then export a
clean EPUB or Kobo KEPUB. It can also edit a book's metadata, split a huge book into volumes by
chapter ranges, copy books straight to a Kobo, and install fonts on it with kerning fixed for
KEPUB books. Built for real-world books, including scraped web novels.

Your original is never changed or deleted: one-file mode writes a new file next to it, and
library mode moves it into an `old/` folder. Fixes only touch text, never the page markup,
unless you choose the optional page-structure repair at the end.

## What it fixes

- **Scraper junk:** site watermarks (even disguised ones), per-chapter site footers, "COMMENT"
  buttons, translator credit lines, zero-width fingerprint characters, lookalike letters.
  Translator's notes ("(T/N: …)") become footnotes at the end of their chapter, or go if you pick that.
- **Whitespace:** stray spaces at paragraph start/end, double spaces, odd non-breaking spaces,
  empty paragraphs.
- **Typography:** space before punctuation, missing space after it, repeated words, ellipses,
  dashes, straight vs curly quotes.
- **Conversion leftovers:** broken line-end hyphenation, ligatures, garbled encodings (mojibake),
  OCR letter swaps (`lsland` to `Island`), paragraphs split mid-sentence, and a note where the
  website dropped words ("the , , , and that I mentioned": terms written like `<this>` vanish).
- **Titles & chapters:** website names in the book title ("Shadow Slave Novel Chapters | Light
  Novel World" becomes "Shadow Slave"), `<unknown>` authors, chapter titles shown twice,
  contents labels that don't match their chapter ("1: Dawn" vs "Chapter 1: Dawn"), a bare
  "Chapter 12" heading with the real title on the line under it (WebToEpub; the heading and the
  contents become "Chapter 12: Dawn"), notes like
  "[Correct title]", doubled separators, duplicate chapters, and gaps in chapter numbers.
- **Spelling:** offline, and it learns names, sounds and jargon from the book itself. A name
  spelled two ways ("Ludger" twice, "Rudger" 18,000 times) is listed with both counts.
- **Grammar (optional):** through LanguageTool. Only a few sure fixes start ticked ("casted",
  "didn't had"); comma-style rules are left out.
- **Page structure (optional, last step):** invalid tags (`<strike>`, `<center>`, `<font>`, a site's own `<subtxt>`),
  attributes and dead links, contents entries for files the book lacks, invalid toc.ncx ids, and
  chapters written as loose HTML instead of XHTML (see [HTML chapters](#html-chapters)).
- **Your own rules:** find-and-replace patterns for the quirks of the sites you read from
  (see [Your rules](#your-rules-u)).

Anything that might be deliberate (names, dialect, verse indents, scene breaks) is skipped or
listed unselected, so nothing changes unless you pick it.

## Install

Needs Python 3.11+. Install it as a command you can run from any folder, like `git` or `claude`:

```bash
# with uv (https://docs.astral.sh/uv/)
uv tool install "./sift[hunspell]"
uv tool update-shell              # once, then open a new terminal

# or with pipx
pipx install "./sift[hunspell]" && pipx ensurepath
```

### With Nix

The repository is a flake (Linux and Apple Silicon Macs):

```bash
nix run github:OWNER/sift                # try it without installing (OWNER = your GitHub user)
nix profile install .                    # install from a checkout
nix run .#sift-full -- --grammar b.epub  # variant with LanguageTool grammar checks (adds Java)
nix develop                              # dev shell: python, pytest, ruff, epubcheck, kepubify
```

The package includes the Hunspell dictionary and puts kepubify on its PATH, so KEPUB output uses
kepubify automatically. It also adds Sift, with its icon, to your desktop's app launcher: it opens
in a terminal, in library mode, or on the EPUB you open with it. The build runs the test suite.
For NixOS or home-manager, add `sift.overlays.default` to `nixpkgs.overlays` and install
`pkgs.sift-epub` (or `pkgs.sift-epub-full`). The overlay uses `sift-epub` because nixpkgs already
has a `pkgs.sift`, an unrelated grep tool.

### Same command name as the grep tool

The command is `sift`. If you also have the grep-like tool [sift](https://github.com/svent/sift)
installed, whichever comes first on your PATH wins. `python -m sift` always runs this one.

### Extras

`hunspell` adds a second dictionary (fewer false spelling flags). Optional extras:

- `[grammar]` for grammar checks (needs Java 17+), e.g. `uv tool install "./sift[hunspell,grammar]"`.
- [kepubify](https://pgaskin.net/kepubify/) on your PATH for the best KEPUB output. Without it a
  built-in converter is used.

## Use

### Map of the app

Every screen and action, laid out like a folder tree: each level is a screen or dialog opened
from the one above, with its key in brackets. Esc closes any dialog or stops a scan.
`sift book.epub` skips the library and opens the review screen for that book.

```text
sift (library: the books in your folder)
├── Clean the highlighted book (Enter)
│   └── Review screen
│       ├── Move, open a group (arrows, Enter)
│       ├── Tick or untick a fix or group (x / Space)
│       ├── Tick all / none in this section (a / n)
│       ├── Type your own fix (e)
│       ├── Ignore a spelling (i)
│       ├── Edit metadata (m)
│       ├── Help (?)
│       ├── Leave without changing the book (q)
│       └── Apply (Ctrl+A)
│           ├── Also repair page structure (tick box)
│           ├── Copy to your Kobo (tick box, when one is connected)
│           └── Save as EPUB or KEPUB (buttons)
├── Mark or unmark a book (Space)
├── Mark all books shown (a)
├── Clean the marked books, no review (b)
│   └── Clean as EPUB or KEPUB, repair page structure (buttons, tick box)
├── Update from a newer download (d)
│   └── Pick the file, then review only the new text
├── Edit metadata (m)
│   └── Save (Ctrl+S)
├── Split into volumes (v)
│   ├── Add the highlighted chapter to the ranges (Enter)
│   └── Split (Ctrl+S)
├── Send to Kobo (k)
│   └── Send as KEPUB or EPUB, eject when done (buttons, tick box)
├── Rename files from metadata (n)
├── Fonts for your Kobo (f)
│   ├── Install on the Kobo (i)
│   ├── Remove from the Kobo (d)
│   ├── Choose the fonts folder (c)
│   └── Reload (r)
├── Your rules (u)
│   ├── Count matches in the book (Ctrl+T)
│   └── Save (Ctrl+S)
├── Search (/)
├── Sort (o)
├── Refresh the list (r)
├── Choose another books folder (c)
├── Settings (s)
│   ├── Theme, output format, Kobo folder, rename pattern, language
│   ├── Clear saved scans (button)
│   └── Save (Ctrl+S)
├── Messages shown so far (l)
├── Help (?)
├── Command palette: every action by name (Ctrl+P)
└── Quit (q)
```

### Library mode: `sift`

Run `sift` with no arguments. The first time, it asks for the folder that holds your EPUB
files and remembers it (in `~/.config/sift/settings.json`). Then it lists the books there,
with their title, author, series and format (EPUB or KEPUB). The list's border shows the count
and sort order, with the highlighted book's file name underneath. The footer shows only the common keys: press `?` for all of
them, or Ctrl+P to search every action by name.

| Key | Action |
| --- | --- |
| Enter | Clean the highlighted book (review screen) |
| Space | Mark or unmark a book; `a` marks every book shown (again: clears) |
| `b` | Clean the marked books without reviewing them (see below) |
| `m` | Edit the highlighted book's metadata |
| `v` | Split the highlighted book into volumes (not shown in the footer) |
| `d` | Update the highlighted book from a newer download: only new chapters to review (see [Update from a newer download](#update-from-a-newer-download); not shown in the footer) |
| `k` | Copy the marked books (or the highlighted one) to your Kobo, then eject it |
| `f` | Fonts: install font families on your Kobo, remove old ones |
| `n` | Rename the marked books (or the highlighted one) from their metadata |
| `u` | Your rules: edit and try your own find-and-replace fixes |
| `/` | Search by title, author, series or file name; accents and case don't matter (Esc clears; not shown in the footer) |
| `o` | Sort by title, author, series, newest or file name; titles ignore a leading "The", "A" or "An" and "Book 2" comes before "Book 10" (remembered; not shown in the footer) |
| `s` | Settings: your defaults |
| `c` / `r` | Change the folder / refresh the list (not shown in the footer) |
| `?` | Help: what the screen is for and all its keys (every screen has one) |
| `l` | Messages: every message shown since Sift started, in case a notice vanished before you read it (every screen) |
| Ctrl+P | Command palette: every action and theme, searchable by name |
| `q` | Quit |

Enter scans the book with a progress bar, opens the review screen, and writes the cleaned book,
all without leaving the app; you land back on the list with the book's status updated. Esc stops
a scan (or a batch, between books) without changing anything. Saving can't be interrupted:
quitting waits until the book is safely in place. If a scan seems stuck, press Ctrl+Q twice to
leave right away (a scan never writes anything).

When you clean a book, the original moves to an `old/` folder inside your library and the
cleaned book takes its place (as `Book.epub`, or `Book.kepub.epub` for KEPUB). The change log
goes next to the original in `old/`. Nothing is ever overwritten: a name clash in `old/` becomes
`Book (2).epub`. Books with an original in `old/` show as "cleaned". If another program changes
a book while you are reviewing it (or editing its metadata), Sift doesn't save over it: open it
again to clean the new version.

You can have Sift open on the same folder in two windows. The second one says so when it
opens; saves take turns (one waits a moment for the other), names are never taken twice, and
a book the other window just saved is never saved over. This works for windows on the same
computer; for a library on a network share used from two computers at once, keep to one. Names Sift makes are kept under the 255-byte file-name limit,
so very long titles (in Chinese, each character takes 3 bytes) are shortened.

**Why `.kepub.epub`?** A Kobo only uses its KEPUB engine (faster page turns, reading stats) for
files whose name ends in exactly `.kepub.epub`. Named `.kepub` it doesn't list the book at all,
and named `.epub` it opens it as an ordinary EPUB. So KEPUB files keep that name on disk, and
inside Sift they show as "Book" with KEPUB in the Format column instead.

```bash
sift                          # open the library (asks for the folder the first time)
sift --dir ~/Books            # switch to another folder and open it
sift --forget-dir             # forget the saved folder
```

### One file: `sift book.epub`

```bash
sift book.epub                 # writes book.fixed.epub next to the original
sift book.epub --report-only   # print the grouped report, change nothing
```

Each fixed copy gets a change log listing every edit, saved as `changes/book.fixed.epub.changes.json`
in a `changes/` folder beside it (made when needed), so the folder of books holds only books.

Each run does one thing: options that pick what Sift does (`--auto`, `--report-only`, `--meta`/`--set`,
`--chapters`, `--split`, `--test-rules`, `--fonts`, `--dir`...) can't be combined, and Sift says so
instead of guessing. The report goes to standard output; progress bars, notes and warnings go to
standard error, so `sift book.epub --report-only > report.txt` holds just the report.

| Option | What it does |
| --- | --- |
| `--auto` | No review screen: apply the default fixes (works with several files) |
| `--format epub\|kepub` | Output format for `--auto` (default: your setting, else the book's own format) |
| `--skip CHECK[:GROUP]` | With `--auto`: leave out these fixes, e.g. `--skip 'repeat:was was'` (repeatable) |
| `--to-kobo` | With `--auto`: copy the cleaned books to the connected Kobo (as KEPUB if your settings say, or as `--format` says; your local files keep their format), then eject it as your settings say |
| `--update CLEANED` | The book is a newer download of `CLEANED`: repeat its fixes and metadata, review only new text |
| `--no-cache` / `--clear-cache` | Scan again / delete all saved scans |
| `--test-rules` | Show what your rules would change in a book, change nothing (see Your rules) |
| `--rules FILE` / `--no-rules` | Use another rules file / skip your rules for this run |
| `--theme NAME` / `--themes` | Colour theme for this run / list themes and check themes.toml |
| `--fonts PATH...` | Check fonts; add `--to-kobo` to install or `--out DIR` to write them (see Fonts) |
| `--kobo-fonts` | List the fonts on the connected Kobo |
| `--chapters` | List the chapters and their numbers (for choosing split ranges) |
| `--split RANGES` | Split into volumes, e.g. `"1-500, 501-"` or `"every 500"` |
| `--split-title PATTERN` | Volume title pattern (default `{title} Vol. {n}`) |
| `-o PATH` | Output file, or a folder (ending in `/`, made if needed) to put `book.fixed.epub` in |
| `--lang en-GB` | Language (default: the book's own setting) |
| `--no-spelling` | Skip the spelling check |
| `--grammar` | Run LanguageTool locally (`--lt-remote URL`, `--lt-public` also exist) |
| `--ignore-words FILE` | Extra words to never flag |
| `--spell-freq-ignore N` | Treat unknown words seen N+ times as jargon (default 5, 0 = off) |
| `--report-only` | Report and exit |
| `--context` | With `--report-only`: show each check's name for `--skip`, and examples from the book |
| `--examples N` | With `--context`: examples per group (default 3) |

The scan options (`--lang`, `--no-spelling`, `--grammar`, `--ignore-words`, `--spell-freq-ignore`,
`--rules`, `--no-rules`) also work in library mode.

### Your rules (`u`)

Every site has its own quirks: a credit line on every chapter, `[TL Note: ...]` asides, a name
the translator always spells wrong. Write a rule once and every book gets it. Rules live in
`~/.config/sift/rules.toml`; press `u` in the library to edit them with checking as you type.

```toml
[[rule]]
name = "Translator notes in brackets"
find = '\s*\[(?:TL|T/N|TN)(?:\s*note)?\s*:[^\]]*\]'
regex = true
ignore_case = true

[[rule]]
name = "Credit lines"
find = '(?:translator|editor)\s*:\s*\S.*'
regex = true
ignore_case = true
remove_paragraph = true

[[rule]]
name = "Gu Master"
find = "Gu master"
replace = "Gu Master"
whole_word = true
books = ["Reverend*"]
```

| Setting | Meaning |
| --- | --- |
| `name` | Label in the review (default: the `find` text) |
| `find` | Text to look for (required) |
| `replace` | What to put instead. Empty or left out deletes the match (and one space next to it) |
| `regex` | `find` is a regular expression; `replace` can use `\1` or `\g<name>` |
| `ignore_case` | "TL Note" also matches "tl note" |
| `whole_word` | "Gu" matches the word Gu, not the start of "Guard" |
| `selected` | `false`: listed in the review but not ticked (default `true`) |
| `remove_paragraph` | Delete paragraphs that are nothing but one match, like credit lines |
| `titles` | Also fix chapter titles and contents labels (default: body text only) |
| `books` | Only in books whose title or file name matches one of these, like `["Reverend*"]` |

How they behave:

- Each rule is a group in the review's first section, **Your rules**, ticked or not as you chose,
  and unattended cleaning (`b`, `--auto`) applies the ticked ones.
- `remove_paragraph` only removes a paragraph when the pattern, matched from its start, covers
  all of it, so "Please support the translator. Then the rain began." is kept. End such patterns
  at the sentence (`[^.!?]*[.!?]`) rather than with `.*`. Headings that are link targets are
  listed as a note instead of removed, like other junk headings.
- Zero-width characters hidden between words by scrapers don't stop a rule from matching.
- Your rules win over the built-in fixes where both touch the same text.
- A rule with a mistake (bad pattern, unknown setting) is skipped with a warning; the others
  still run. Changing a rule means a fresh scan instead of a saved one.
- A pattern with a repeat inside a repeat, like `(\w+\s?)+`, gets a warning: on a long
  paragraph it can take minutes or hours to match. Rewrite it with a single repeat if you can.

The editor lists each rule (or what's wrong with it), shows a typed sample before and after,
and Ctrl+T counts each rule's matches in the highlighted book, with examples. Ctrl+S saves. The
first time, it starts with commented example rules.

```bash
sift book.epub --test-rules                   # counts and examples for each rule
sift book.epub --auto --rules site-rules.toml # another rules file for this run
sift book.epub --no-rules                     # without your rules
```

### Edit metadata

Change the title, authors, series and number, language, publisher, date, tags, description or
cover. Three ways:

- **Library:** highlight a book and press `m`. Ctrl+S (or Enter in a field) saves; Esc cancels.
  The edited book replaces the original, which moves to `old/` like a cleaned book.
- **While reviewing fixes:** press `m`. The changes are saved together with your fixes.
- **One file, from the shell:**

```bash
sift book.epub --meta                                   # open the form
sift book.epub --set title="The Long Road" --set "authors=Ann Lee & Bo Chen"
sift book.epub --set series="Long Road" --set series_index=2 --set cover=~/cover.jpg
```

`--set` fields: `title`, `authors` (separate with ` & `), `series`, `series_index`, `language`,
`publisher`, `date` (`2024`, `2024-05` or `2024-05-31`), `tags` (separate with commas),
`description`, `cover` (a JPEG, PNG or GIF). One-file mode writes `book.fixed.epub` as usual.

Works with EPUB 2 and EPUB 3. Series are written both the calibre way (read by Kobo) and the
EPUB 3 way. Illustrators, translators and other contributors are kept when you change the
authors. A new cover of a different image type gets the right file extension, and the cover page
is updated to point at it. Each change is listed in the `.changes.json` log (in `old/` in library
mode, in `changes/` beside the new file in one-file mode).

### Clean several books unattended

Mark books with Space (or `a` for all), press `b`, and choose EPUB or KEPUB. Each book gets the
fixes that are on by default in the review screen; for a book you reviewed before, your picks
from then are used instead. Options in the dialog: repair page structure, rename with your
pattern, and copy everything to your Kobo (ejected once at the end). A report lists what happened
to each book; a book that fails is left untouched and the rest carry on.

From the shell: `sift --auto *.epub` cleans each file to `name.fixed.epub` the same way
(`--format kepub` to choose the format).

### Update from a newer download

A web novel keeps growing: you clean 866 chapters, and a month later the site has 900. Download
the new copy and press `d` on the cleaned book in the library (or run
`sift new.epub --update old.fixed.epub`). Sift scans the download and, for every paragraph it
has seen before, does exactly what you did last time: the fixes you ticked, typed or left alone.
Only findings in new or changed text are left for review, the cleaned book's title, authors,
series and cover are kept, and the result takes the cleaned book's place (which moves to `old/`).

This reads the change log of the last clean: in `old/` (library) or `changes/` (one file).
Logs record a short fingerprint of each paragraph; a library log from before that is read
together with the original beside it in `old/`.

### Rename from metadata

Press `n` and type a pattern; a live preview shows each new name.

```
{author} - {series} {index} - {title}    ->  Gu Zhen Ren - Reverend Insanity 01 - Vol. 1.epub
{title}[ by {author}]                    ->  Shadow Slave.epub (no author: the [part] is left out)
```

Fields: `{title}`, `{author}`, `{authors}`, `{series}`, `{index}` (zero-padded), `{year}`.
A part between " - " with no value is left out, and so is `[text]` when a field in it is empty.
Website names are dropped from titles, and characters that are not allowed in file names are
replaced. Names never overwrite another file. The original in `old/` is renamed to match. Tick
"rename after cleaning" to do this automatically.

### Settings (`s`)

Saved in `~/.config/sift/settings.json` and used to pre-fill every dialog and for unattended
cleaning: output format (or ask), repair page structure, copy to Kobo, send as KEPUB, eject, folder on the Kobo,
rename pattern and rename after cleaning, spelling on or off, language, the jargon threshold,
remembering scans, and the colour theme. Command-line options always win.

### Themes

The default is **galaxy**. Sift comes with five dark themes from
[Posting](https://posting.sh), listed first: **galaxy** (purple and pink on deep blue),
**lantern** (warm amber), **aurora** (mint and violet), **midnight-ember** (orange on near
black) and **neon-reef** (teal and coral). Textual's 21 built-in themes (nord, gruvbox, dracula,
catppuccin, solarized, the light ones...) are there too.

Pick a theme in Settings (`s`): the screen changes as you browse the list, and Cancel puts the
old one back. A theme chosen with Ctrl+P > "Change theme" is remembered too.

Make your own in `~/.config/sift/themes.toml` (Settings > **Create example** writes a
starter file with two themes):

```toml
[sepia]
dark = false
primary = "#704214"          # the only required colour; others are worked out from it
background = "#f4ecd8"
surface = "#eadfc8"

[sepia.variables]            # optional: sift's own colours
sift-removed = "#a52a2a" # text a fix deletes (default: the theme's error colour)
sift-added = "#2e6b30"   # text a fix inserts (default: success)
sift-flagged = "#8b6508" # report-only findings (default: warning)
sift-count = "#704214"   # counts in the issue tree (default: accent)
```

Colours: `primary`, `secondary`, `accent`, `foreground`, `background`, `surface`, `panel`,
`boost`, `success`, `warning`, `error`. After editing, press **Reload** in Settings.
`sift --themes` lists every theme and points out mistakes in the file;
`sift --theme nord` uses one for a single run without saving it.

### HTML chapters

EPUB chapters should be XHTML (strict: every tag closed), but some books, often scraped ones,
contain loose HTML (`<br>`, `<p>` without `</p>`, `&nbsp;`). Sift reads those chapters too
and checks them like any other. A chapter you don't change is copied exactly as it was. A
changed one is written the way the book says it is and the way your output needs it:

| The book declares the chapter as | EPUB output | KEPUB output |
| --- | --- | --- |
| XHTML (`application/xhtml+xml`, the usual case) | XHTML: the broken chapter is now valid | XHTML |
| HTML (`text/html`) | HTML, like the original | XHTML, declared as XHTML (Kobo needs it) |

File names never change (a `.html` chapter stays `.html`), so links keep working. Ticking
"Also repair page structure" rewrites every HTML chapter as XHTML, changed or not.

### Saved scans

The first scan of a big book takes a while (about a minute for 5 million words). Sift
saves it, so reopening the same book takes seconds and keeps your selections and typed fixes.
A changed book, other scan settings, or a new Sift version means a fresh scan. Scans are kept
in `~/.cache/sift/scans` (the newest 30). `--no-cache` scans again, `--clear-cache` deletes
them all, and the settings screen can turn this off.

### Split into volumes

Huge web novels are slow on an e-reader. Press `v` in the library to split one into volumes.
The dialog lists every chapter with its number; type one volume per line:

```
1-500: Demon Never Changes      a range, with an optional volume name
501-1000
1001-                           from chapter 1001 to the end
```

Or `every 500` for equal volumes. Pressing Enter on a chapter in the list adds its number for you,
and a live preview shows each volume, or what is wrong with the ranges. Gaps are allowed (you get
a warning), so you can also pull out just the chapters you want.

- Chapter numbers come from the chapter titles ("Chapter 12", "12: Title") when the book numbers
  them consistently; otherwise chapters are numbered 1, 2, 3 by position. `--chapters` shows which.
- The cover and other pages before chapter 1 go into every volume. Unnumbered pages after that
  (side stories) stay with the chapter before them.
- Each volume gets its own title (pattern `{title} Vol. {n}`, also `{first}`, `{last}`, `{name}`),
  the book's title as its series, the volume number, and its own identifier, so readers keep them
  apart. Tables of contents, links between chapters and unused images are tidied up.
- In the library the volumes (`Book Vol. 1.epub`...) replace the book, which moves to `old/`.

From the shell (writes the volumes next to the book and leaves it unchanged):

```bash
sift book.epub --chapters                       # list chapters and their numbers
sift book.epub --split "1-500, 501-1000, 1001-"
sift book.epub --split "every 400" --split-title "{title} Part {n}"
```

### Send to Kobo

Plug in your Kobo and tap **Connect** on it. Then either:

- press `k` in the library: choose **Send as KEPUB** (recommended) or **Send as EPUB**, with
  "Eject the Kobo when done" ticked by default; or
- tick **Copy to (your Kobo) and eject it** in the final dialog after reviewing fixes (or in the
  `b` dialog). It appears only when a Kobo is connected. With "Send as KEPUB" on in Settings (the
  default) the box says **as KEPUB**, and the Kobo gets a KEPUB even if you saved an EPUB.

Characters the Kobo's FAT storage can't hold (`: ? * " < > |`) are left out of the name on the
device, so `Re:Zero.epub` arrives as `Re-Zero.epub`.
If the book is already on the Kobo (same file name, any folder), that copy is replaced in place,
so your reading position is kept. A file with the same name whose title, authors or series place
say it is a different book ("Volume 1.epub" of another series) is left alone, and the new book
gets a name of its own. A copy under another file name but with the same title and authors
(and the same place in a series) is replaced too, unless you have started reading it or Sift can't tell:
then both stay and Sift tells you. This is the one time Sift deletes a file you already had: an unread
second copy of the book, on the Kobo only. Books without a real title or author are never matched, and
a book already stored on the Kobo is never overwritten or deleted. Other books go to the **Folder on the
Kobo** from Settings (the top of the drive if empty), named by your rename pattern if you set one. The Kobo is found
by the hidden `.kobo` folder on the drive (Linux, macOS and Windows); ejecting uses `udisksctl`,
`gio` or `umount` on Linux, `diskutil` on macOS and Explorer on Windows. If your Kobo is mounted
somewhere unusual, set `SIFT_KOBO=/path/to/kobo`.

### Fonts for your Kobo (`f`)

Press `f`, choose the folder where you keep fonts (remembered), and pick a family. Sift reads
`.ttf`, `.otf`, `.woff` and `.woff2` files, including inside `.zip` downloads from Google Fonts or
a foundry, and groups them by family. The right side lists the fonts already on the Kobo.

| Key | Action |
| --- | --- |
| `i` | Install the highlighted family on the Kobo |
| `d` | Remove the highlighted family from the Kobo (asks first) |
| `c` / `r` | Change the fonts folder / read everything again |

What it does for you:

- **Picks the four styles a Kobo uses** (Regular, Italic, Bold, Bold Italic), choosing weight 400
  and 700 from families with many weights, and never passing Regular off as Bold.
- **Variable fonts** (one file for every weight, common on Google Fonts) are turned into those
  four static files, which the Kobo needs.
- **The Kobo fix** (on by default; a checkbox, and in Settings):
  - adds an old-style `kern` table: Kobo's KEPUB renderer ignores modern (GPOS) kerning, so
    without it letters like "AV" or "To" sit too far apart in KEPUB books. Up to 10,000 pairs,
    plain letters and punctuation first;
  - names the family "KF ..." (the convention from the ebook-fonts project), so fixed fonts
    never clash with the originals or the Kobo's own fonts;
  - spells out numbers in the name ("Source Serif 4" becomes "KF Source Serif Four"), because
    the Kobo hides fonts with digits in their name.
- Files go to the `fonts` folder on the Kobo (created if needed). An older version of the same
  family is replaced; restart the Kobo after replacing a font so it notices.

From the shell:

```bash
sift --fonts ~/Downloads/Literata.zip             # check a font: styles, kerning, notes
sift --fonts ~/Fonts --to-kobo                    # install every family in a folder
sift --fonts Lora.zip --out ~/kobo-fonts          # just write the Kobo-ready files
sift --fonts Lora.zip --to-kobo --no-kobo-fix     # copy without the fix
sift --kobo-fonts                                 # what's on the Kobo
```

### The review screen

The left box lists what was found, by section and then by check, each line starting with its
count ("15,155× Ellipsis normalization"). Groups with fixes ticked come first, then the
suggestions. Opening a group lists every place, named by chapter ("Ch. 12 ¶4"). The right box
previews the highlighted change in its paragraph. The line above the footer shows how many
fixes will be applied. A book that uses straight quotes gets one line for changing them all to
curly quotes instead of one line per quote; a chapter that misspells on purpose (a narrator
like Charlie in Flowers for Algernon) gets one group for its words.

| Key | Action |
| --- | --- |
| arrows, Enter | Move, open a group |
| `x` / space | Tick or untick the highlighted item (a whole group or check at once) |
| `a` / `n` | Tick all / none in this section (not shown in the footer) |
| `e` | Type your own replacement |
| `i` | Ignore a spelling word (saved for future books) |
| `m` | Edit the book's metadata (saved with the fixes) |
| Ctrl+A or Apply | Choose EPUB or KEPUB; optionally repair page structure and copy to your Kobo |
| `?` | Help: how the review works and every key |
| `q` or Quit | Leave without changing the book (asks first if you changed any ticks) |

## Development

```bash
uv sync --all-extras          # exact versions from uv.lock (or: pip install -e ".[dev,hunspell]")
uv run pytest                 # about 400 tests, under a minute (tests/README.md is the test plan)
uv run ruff check . && uv run ruff format .
```

With Nix, `nix develop` (or `direnv allow`) gives Python with every dependency, pytest, ruff,
epubcheck, kepubify and a `sift` that runs the code in `src/`; `nix flake check` builds the
package, runs the tests and lints. [CLAUDE.md](CLAUDE.md) has the module layout, the rules for
changes and the details that surprise people.

### How it works

```
EpubBook.load()   book.py     read the ZIP, parse chapters, build Paragraphs
scan()            scan.py     each checker: prepare(book) once, then check(paragraph) -> Findings
group_issues()    scan.py     Issues grouped by (checker, key), sorted into sections
ReviewScreen      tui/        you tick issues, then pick EPUB/KEPUB (+ page-structure repair)
apply_fixes()     apply.py    text edits, then zero-width stripping, then block edits
write_epub()      writer.py   or make_kepub() in kepub.py; writes a temp file, validates, renames
```

`session.py` holds every step except the review as plain functions (cleaning, metadata, splitting,
sending to the Kobo, batches), so the command line, the library app and the tests run the same code.
They return `Report`s (a message and its level) rather than printing.

The key idea is the text map. HTML splits text across nodes (`<p>He said <em>no</em> twice.</p>`
is `p.text`, `em.text` and `em.tail`); `book.py` joins them into one string per paragraph and
records which node owns each piece. Checkers search that string and return offsets; `apply.py`
maps each changed character back to its node, so the markup itself never changes. When two
findings overlap, the checker with the higher `priority` wins (a "misspelling" inside a
watermark that is about to be deleted is dropped). Anything that might be deliberate starts
unticked, and `--auto` applies exactly what the review would pre-select.

### Adding a checker

Pick the module in `src/sift/checkers/` that fits (a new module must be imported in
`checkers/__init__.py`) and register a class:

```python
@register
class SpaceBeforePercent(RegexChecker):
    """'50 %' -> '50%'."""

    id, section, title = "space_percent", TYPO, "Space before percent sign"
    rx = re.compile(r"(?<=\d) +(?=%)")

    def fix(self, m, para):
        return "", "space before %"  # (replacement, group key[, default])
```

`RegexChecker` runs `rx` over `para.visible` (the text without stray zero-width characters).
For anything more complex, subclass `Checker` and yield `Finding`s from `check(para)`; use
`prepare(book, cfg)` for whole-book statistics. Set `default_selected = False` if the fix could
be deliberate, and `languages = {"en"}` if it only makes sense in some languages. Every new
check needs a test that it finds the problem and a red herring it must leave alone.

### Testing against real books

Real books always find new cases, so compare the report before and after a change, and check
the output with EPUBCheck:

```bash
git stash && sift book.epub --report-only > before.txt && git stash pop
sift book.epub --report-only > after.txt
diff before.txt after.txt                 # every difference should be intended
java -jar epubcheck.jar book.fixed.epub   # must not add errors
```

When a real book shows a false positive, copy the smallest piece of text that triggers it into
a sample in `tests/support/samples.py` and add a test that it is not flagged.

### Security

Books come from the internet, so Sift treats them as untrusted:

- Every XML parse uses `book.xml_parser()`: no entity expansion, DTD loading or network
  (CVE-2026-41066), and unknown entities are read as text, so "billion laughs" can't expand.
  Loose-HTML chapters use lxml's HTML parser with network access off and are rebuilt element
  by element.
- Nothing is extracted to disk (so `../../.bashrc` paths are harmless), books that expand past
  1.5 GB are refused, DRM-encrypted books are refused, and font files over 30 MB are skipped.
- Installed font file names keep only letters, digits, `-` and `_`.
- Outputs go to temp files first and originals move to `old/`; nothing is overwritten.
- Rules that can backtrack for ages, like `(a+)+`, get a warning.

`tests/security/test_untrusted_books.py` checks the parser settings with booby-trapped books.

Each dependency minimum in `pyproject.toml` is the oldest release with no known vulnerability,
with the CVE in a comment, so don't lower one without checking. Transitive packages that matter
(pygments, markdown-it-py, the grammar extra's network stack) get floors too, because pip keeps
an old installed copy unless something asks for newer. Development and CI use `uv.lock` (exact,
hashed versions); CI runs pip-audit on every push and every Monday, Dependabot opens update
pull requests, and a weekly job moves `flake.lock` to the newest nixpkgs. GitHub Actions are
pinned to commit hashes.

```bash
uv export --locked --all-extras --no-emit-project --format requirements-txt > locked.txt
uvx pip-audit -r locked.txt --require-hashes --disable-pip   # audit the locked versions
uv lock --upgrade && uv run pytest                           # move everything to the newest
```

After a new CVE: raise the minimum in `pyproject.toml` (with the CVE in a comment) and run
`uv lock`; add the package to the matching list in `flake.nix` if it isn't there; run the tests
and `nix flake check`. That check fails when nixpkgs has anything older than a floor; until
nixpkgs catches up, add a `securityUpdates` entry in `flake.nix` (see the urllib3 one), which
switches itself off once nixpkgs has the fix.

kepubify, EPUBCheck and Java are separate programs: keep them updated with your package manager.
`--lt-public` sends text to languagetool.org; use `--lt-remote` with your own server for
private books.

## Credits

The look of the app (rounded titled boxes that light up when focused, one-line controls, slim
scrollbars) and the five default themes come from [Posting](https://posting.sh) by Darren
Burns: galaxy and aurora from Posting (Apache 2.0), lantern, midnight-ember and neon-reef from
its [Terma](https://github.com/darrenburns/terma) themes (MIT). The interface is built with
[Textual](https://textual.textualize.io).
