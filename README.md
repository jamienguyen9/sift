<p align="center">
  <img src="assets/sift.svg" alt="Sift logo: a purple S on a book cover, ending in a bookmark ribbon" width="160">
</p>

# Sift

Sift finds and fixes text problems in EPUB ebooks. It shows everything it found in a terminal
app, you choose which fixes to apply, and it saves a clean copy as an EPUB or as a Kobo KEPUB.
It was built for real-world books, especially web novels saved from websites, which tend to
collect site watermarks, stray spaces and broken chapter titles.

Sift can also edit a book's metadata, split a very long book into volumes, copy books to a Kobo
e-reader, and install fonts on the Kobo with their kerning fixed for KEPUB books.

Sift keeps your original file. When you clean a single book, the cleaned copy is saved next to
it under a new name. When you clean a book in library mode, the cleaned copy takes the book's
place and the original moves into an `old/` folder, so you can always go back to it.

Fixes change the words and spaces of a book. The HTML tags that lay out each page stay as they
were. If a book's tags are themselves broken, you can choose a separate page-structure repair
as the last step.

![The review screen: problems found in a scraped web novel, grouped by section, with a preview of the highlighted fix](assets/screenshots/review.svg)

## What it fixes

- **Scraper junk:** text that websites add to their pages. This includes site watermarks (also
  ones disguised with lookalike letters), footers repeated on every chapter, "COMMENT" buttons,
  translator credit lines, and invisible zero-width characters that some sites use to fingerprint
  copies. Translator's notes ("(T/N: …)") are moved into footnotes at the end of their chapter,
  or removed if you prefer.
- **Whitespace:** spaces at the start or end of a paragraph, double spaces, unusual
  non-breaking spaces, and empty paragraphs.
- **Typography:** a space before punctuation or a missing space after it, repeated words
  ("the the"), three dots where an ellipsis belongs, hyphens used as dashes, and straight quotes,
  which can all be changed to curly ones.
- **Conversion leftovers:** problems left behind when a book was converted from another format.
  These are words broken by line-end hyphens, ligatures, characters garbled by the wrong text
  encoding (mojibake), OCR letter mix-ups (`lsland` for `Island`), and paragraphs split in the
  middle of a sentence. Sift also points out places where a website dropped words. For example,
  "the , , , and that I mentioned" is what is left when a site deletes every term written like
  `<this>`.
- **Titles and chapters:** website names in the book title ("Shadow Slave Novel Chapters | Light
  Novel World" becomes "Shadow Slave"), authors listed as `<unknown>`, chapter titles shown twice,
  table-of-contents labels that don't match their chapter ("1: Dawn" next to "Chapter 1: Dawn"),
  notes such as "[Correct title]", doubled separators, duplicate chapters, and gaps in chapter
  numbers. Books saved with WebToEpub often have a bare "Chapter 12" heading with the real title
  on the line below it. Sift joins the two into "Chapter 12: Dawn", in the heading and in the
  contents.
- **Spelling:** checked offline. Before checking, Sift reads the whole book to learn the names,
  sounds and invented words it uses. When a name appears in two spellings ("Ludger" twice,
  "Rudger" 18,000 times), both are listed with their counts, so you can see which one is the typo.
- **Grammar (optional):** checked with LanguageTool. Only a few fixes that are almost always
  right start ticked ("casted", "didn't had"). Rules about comma style are left out, because they
  are a matter of taste.
- **Page structure (optional, last step):** invalid tags (`<strike>`, `<center>`, `<font>`, or a
  site's own `<subtxt>`), invalid attributes and dead links, contents entries that point to files
  the book doesn't have, invalid toc.ncx ids, and chapters written as loose HTML where an EPUB
  expects XHTML (see [HTML chapters](#html-chapters)).
- **Your own rules:** find-and-replace patterns for the quirks of the sites you read from
  (see [Your rules](#your-rules-u)).

Some things that look like mistakes are often deliberate: character names, dialect, indented
verse and scene breaks. Sift skips these, or lists them unticked as suggestions for you to look
at. The ticked fixes are the ones Sift applies, and you decide what is ticked.

## Install

You need Python 3.11 or newer. These commands install `sift` as a command you can run from any
folder, like `git` or `claude`:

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

The package includes the Hunspell dictionary and kepubify, so KEPUB output uses kepubify
automatically. It also adds Sift and its icon to your desktop's app launcher. Opened from the
launcher, Sift starts in a terminal, either in library mode or on the EPUB file you opened with
it. Building the package runs the test suite.

For NixOS or home-manager, add `sift.overlays.default` to `nixpkgs.overlays` and install
`pkgs.sift-epub` (or `pkgs.sift-epub-full`). The overlay calls the package `sift-epub` because
nixpkgs already has a `pkgs.sift`, which is an unrelated grep tool.

### Same command name as the grep tool

The command is `sift`. If you also have the grep-like tool [sift](https://github.com/svent/sift)
installed, typing `sift` runs whichever one comes first on your PATH. `python -m sift` always
runs this one.

### Extras

The `hunspell` extra adds a second dictionary, so fewer correct words get flagged as
misspellings. Two more pieces are optional:

- `[grammar]` adds grammar checks and needs Java 17 or newer, for example
  `uv tool install "./sift[hunspell,grammar]"`.
- [kepubify](https://pgaskin.net/kepubify/) on your PATH gives the best KEPUB output. Without it,
  Sift uses its own built-in converter.

## Use

### Map of the app

This tree lists every screen and what you can do there. Each line is an action, with its key in
brackets. Lines indented under an action belong to the screen or dialog that action opens. For
example, Enter in the library opens the review screen, and Ctrl+A on the review screen opens the
dialog where you save the book.

Esc closes any dialog and stops a scan. `sift book.epub` starts on the review screen for that
book and skips the library.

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

Run `sift` with no arguments. The first time, Sift asks which folder holds your EPUB files and
remembers the answer in `~/.config/sift/settings.json`. After that it opens on a list of the
books in that folder, with each book's title, author, series and format (EPUB or KEPUB). The top
of the list shows how many books there are and how they are sorted, and the bottom shows the
file name of the highlighted book. The footer shows the most common keys. Press `?` to see all
of them, or Ctrl+P to search for any action by name.

![The library: twelve books with their title, author, series, format, size, date and whether they were cleaned](assets/screenshots/library.svg)

| Key | Action |
| --- | --- |
| Enter | Clean the highlighted book (opens the review screen) |
| Space | Mark or unmark a book; `a` marks every book shown, and pressing it again unmarks them |
| `b` | Clean the marked books without reviewing them (see below) |
| `m` | Edit the highlighted book's metadata |
| `v` | Split the highlighted book into volumes (not shown in the footer) |
| `d` | Update the highlighted book from a newer download, reviewing only the new chapters (see [Update from a newer download](#update-from-a-newer-download); not shown in the footer) |
| `k` | Copy the marked books (or the highlighted one) to your Kobo, then eject it |
| `f` | Fonts: install font families on your Kobo, remove old ones |
| `n` | Rename the marked books (or the highlighted one) from their metadata |
| `u` | Your rules: edit and try your own find-and-replace fixes |
| `/` | Search by title, author, series or file name; accents and capital letters don't matter (Esc clears; not shown in the footer) |
| `o` | Sort by title, author, series, newest or file name. Title order skips a leading "The", "A" or "An", and puts "Book 2" before "Book 10" (remembered; not shown in the footer) |
| `s` | Settings: your defaults |
| `c` / `r` | Change the folder / refresh the list (not shown in the footer) |
| `?` | Help: what the screen is for and all its keys (every screen has one) |
| `l` | Messages: every message shown since Sift started, in case one disappeared before you read it (every screen) |
| Ctrl+P | Command palette: every action and theme, searchable by name |
| `q` | Quit |

Pressing Enter on a book does the whole job inside the app. Sift scans the book while a progress
bar runs, opens the review screen so you can choose fixes, and then saves the cleaned book. You
land back on the list, where the book now shows as "cleaned".

Esc stops a scan, and the book stays as it was. In a batch, Esc stops between one book and the
next. A save can't be stopped halfway. If you quit while a book is being saved, Sift waits until
the save has finished, so the file on disk is always complete. If a scan seems stuck, press
Ctrl+Q twice to quit at once. That is safe, because a scan only reads the book.

This is what happens to the files when you clean a book in the library:

1. The original moves to an `old/` folder inside your library. If `old/` already has a file with
   that name, the original is saved as `Book (2).epub` instead, so both are kept.
2. The cleaned book is saved where the original was, as `Book.epub` (or `Book.kepub.epub` for
   KEPUB).
3. A change log that lists every edit is saved next to the original in `old/`.

A book with an original in `old/` shows as "cleaned" in the list.

Before saving, Sift checks that the book on disk is still the one it scanned. If another program
changed the book while you were reviewing it or editing its metadata, Sift skips the save, which
keeps the other program's changes. Open the book again to clean the new version.

You can have Sift open on the same folder in two windows. The second window tells you that
another one is open. Saves take turns, so when both windows save at the same moment, one waits
for the other. Before saving, each window also checks that the other one hasn't just saved the
same book or taken the same file name. This works for windows on one computer. If your library
is on a network share, use it from one computer at a time.

File names can be at most 255 bytes long, and Sift shortens the names it makes to fit. This
mostly matters for long titles in scripts like Chinese, where each character takes 3 bytes.

**Why `.kepub.epub`?** A Kobo has two engines for showing books. Its KEPUB engine gives faster
page turns and reading stats, and the Kobo only uses it for files whose name ends in exactly
`.kepub.epub`. A file ending in `.epub` opens in the ordinary EPUB engine, and a file ending in
just `.kepub` doesn't show up on the Kobo at all. That is why KEPUB files keep the long ending
on disk. Inside Sift they are listed by title, with KEPUB in the Format column.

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

Each fixed copy comes with a change log that lists every edit. It is saved as
`changes/book.fixed.epub.changes.json`, in a `changes/` folder next to the book, which Sift makes
the first time it needs it. With the logs in their own folder, the book folder holds only books.

Each run of `sift` does one job. The options that choose the job (`--auto`, `--report-only`,
`--meta`/`--set`, `--chapters`, `--split`, `--test-rules`, `--fonts`, `--dir`...) can't be
combined. If you give two of them, Sift says which ones clash and stops before reading or writing
anything.

The report goes to standard output. Progress bars, notes and warnings go to standard error. That
way `sift book.epub --report-only > report.txt` saves just the report, and two reports can be
compared with `diff`.

| Option | What it does |
| --- | --- |
| `--auto` | Skip the review screen and apply the fixes that start ticked (works with several files) |
| `--format epub\|kepub` | Output format for `--auto` (default: your setting, or else the book's own format) |
| `--skip CHECK[:GROUP]` | With `--auto`: leave out these fixes, e.g. `--skip 'repeat:was was'` (repeatable) |
| `--to-kobo` | With `--auto`: copy the cleaned books to the connected Kobo, then eject it if your settings say so. The Kobo gets KEPUB when your settings ask for it, or whatever `--format` says; your own files keep their format |
| `--update CLEANED` | The book is a newer download of `CLEANED`: repeat its fixes and metadata, and review only the new text |
| `--no-cache` / `--clear-cache` | Scan again / delete all saved scans |
| `--test-rules` | Show what your rules would change in a book, without changing it (see Your rules) |
| `--rules FILE` / `--no-rules` | Use another rules file / skip your rules for this run |
| `--theme NAME` / `--themes` | Colour theme for this run / list the themes and check themes.toml |
| `--fonts PATH...` | Check fonts; add `--to-kobo` to install them or `--out DIR` to write them (see Fonts) |
| `--kobo-fonts` | List the fonts on the connected Kobo |
| `--chapters` | List the chapters and their numbers (for choosing split ranges) |
| `--split RANGES` | Split into volumes, e.g. `"1-500, 501-"` or `"every 500"` |
| `--split-title PATTERN` | Volume title pattern (default `{title} Vol. {n}`) |
| `-o PATH` | Output file, or a folder (ending in `/`, made if needed) to put `book.fixed.epub` in |
| `--lang en-GB` | Language (default: the book's own setting) |
| `--no-spelling` | Skip the spelling check |
| `--grammar` | Run LanguageTool on this computer (`--lt-remote URL` and `--lt-public` use a server) |
| `--ignore-words FILE` | A file of extra words to accept as correct |
| `--spell-freq-ignore N` | Treat unknown words that appear N or more times as jargon (default 5, 0 = off) |
| `--report-only` | Print the report and exit, changing nothing |
| `--context` | With `--report-only`: show each check's name (for `--skip`) and examples from the book |
| `--examples N` | With `--context`: examples per group (default 3) |

The scan options (`--lang`, `--no-spelling`, `--grammar`, `--ignore-words`, `--spell-freq-ignore`,
`--rules`, `--no-rules`) also work in library mode.

### Your rules (`u`)

Each website has its own quirks. One adds a credit line to every chapter, another puts
`[TL Note: ...]` asides in the text, and a translator may spell a name the same wrong way every
time. A rule is a find-and-replace you write once, and Sift then applies it to every book. Rules
are kept in `~/.config/sift/rules.toml`. Press `u` in the library to edit them; the editor checks
each rule as you type.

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
| `name` | Label shown in the review (default: the `find` text) |
| `find` | Text to look for (required) |
| `replace` | Text to put in place of the match. Leave it empty or out to delete the match, along with one space next to it |
| `regex` | `find` is a regular expression; `replace` can use `\1` or `\g<name>` |
| `ignore_case` | Capital letters don't matter: "TL Note" also matches "tl note" |
| `whole_word` | Match whole words only: "Gu" matches the word "Gu" and skips the start of "Guard" |
| `selected` | `false` lists the rule's fixes in the review unticked (default `true`: ticked) |
| `remove_paragraph` | Delete paragraphs that consist of one match and nothing else, like credit lines |
| `titles` | Also fix chapter titles and contents labels (default: body text only) |
| `books` | Only use the rule in books whose title or file name matches one of these, like `["Reverend*"]` |

How rules behave:

- Each rule gets its own group in the first section of the review, **Your rules**. Its fixes
  start ticked or unticked, as the rule's `selected` setting says. Unattended cleaning (`b`,
  `--auto`) applies the ticked ones.
- `remove_paragraph` removes a paragraph only when the pattern, matched from the paragraph's
  start, covers the whole paragraph. So "Please support the translator. Then the rain began." is
  kept, because the story goes on after the credit. If such a pattern ends in `.*`, it runs to the
  end of the paragraph and takes the story with it. End it at the sentence instead, with
  `[^.!?]*[.!?]`.
- A heading that a link points to is reported as a note and kept, because removing it would
  break the link. Sift does the same with every junk heading that is a link target.
- Some scrapers hide zero-width characters between words. Rules match across them.
- When a rule and a built-in fix change the same text, the rule's change is used.
- A rule with a mistake in it, such as a bad pattern or an unknown setting, is skipped with a
  warning, and the other rules still run. After you change a rule, the next scan starts fresh,
  because saved scans were made with the old rules.
- A pattern with a repeat inside another repeat, like `(\w+\s?)+`, gets a warning. On a long
  paragraph it can take minutes or hours to match, because the regular expression engine tries
  every way of sharing the text between the two repeats. Rewrite it with a single repeat if you
  can.

The editor lists each rule, or what is wrong with it. It shows a sample text you type, before and
after your rules run. Ctrl+T counts each rule's matches in the highlighted book and shows
examples, and Ctrl+S saves. The first time you open the editor, the file starts with example
rules that are commented out.

```bash
sift book.epub --test-rules                   # counts and examples for each rule
sift book.epub --auto --rules site-rules.toml # another rules file for this run
sift book.epub --no-rules                     # without your rules
```

### Edit metadata

You can change a book's title, authors, series and its number in the series, language,
publisher, publication date, tags, description and cover.

![The metadata editor open over the library, with the book's title, authors, series, language, publisher, date and tags](assets/screenshots/metadata.svg)

There are three ways to open the editor:

- **Library:** highlight a book and press `m`. Ctrl+S, or Enter in any field, saves, and Esc
  cancels. Saving writes a new copy of the book with the new metadata. The copy takes the book's
  place and the original moves to `old/`, the same as when you clean a book.
- **While reviewing fixes:** press `m`. The new metadata is saved along with your fixes when you
  apply them.
- **One file, from the shell:**

```bash
sift book.epub --meta                                   # open the form
sift book.epub --set title="The Long Road" --set "authors=Ann Lee & Bo Chen"
sift book.epub --set series="Long Road" --set series_index=2 --set cover=~/cover.jpg
```

The fields `--set` accepts are `title`, `authors` (separate several with ` & `), `series`,
`series_index`, `language`, `publisher`, `date` (`2024`, `2024-05` or `2024-05-31`), `tags`
(separate with commas), `description` and `cover` (a JPEG, PNG or GIF). One-file mode writes
`book.fixed.epub` as usual.

Sift handles both EPUB 2 and EPUB 3. It writes the series two ways: the calibre way, which Kobo
reads, and the EPUB 3 way. When you change the authors, other contributors such as illustrators
and translators stay listed. If the new cover is a different kind of image (a PNG replacing a
JPEG, say), Sift gives it the right file extension and updates the cover page to show it. Every
change is recorded in the `.changes.json` log. In library mode the log is in `old/`, and in
one-file mode it is in `changes/` next to the new file.

### Clean several books unattended

Mark books with Space (or press `a` to mark all of them), press `b`, and choose EPUB or KEPUB.
Sift cleans each book with the fixes that start ticked on the review screen. For a book you have
reviewed before, it uses the choices you made then. The dialog has three more options: repair
page structure, rename the files with your rename pattern, and copy everything to your Kobo
(which is ejected once, at the end). When the batch finishes, a report says what happened to each
book. If one book fails, that book stays as it was and Sift goes on with the rest.

From the shell, `sift --auto *.epub` does the same and saves each file as `name.fixed.epub`. Add
`--format kepub` to choose the format.

### Update from a newer download

Web novels keep growing. Say you cleaned a book with 866 chapters, and a month later the site has
900. Download the new copy, highlight the cleaned book in the library and press `d` (or run
`sift new.epub --update old.fixed.epub`).

Sift scans the download and compares it with your last clean. For every paragraph it has seen
before, it makes the same choice you made last time: the fixes you ticked, the ones you typed,
and the ones you left unticked. You only review findings in new or changed text. The result
keeps the cleaned book's title, authors, series and cover, and takes its place in the library.
The previous cleaned book moves to `old/`.

For this, Sift reads the change log of your last clean, in `old/` (library) or `changes/` (one
file). Each log stores a short fingerprint of every paragraph, and that is how Sift recognises
the paragraphs it has seen. Older library logs have no fingerprints. For those, Sift reads the
original book next to the log in `old/` instead.

### Rename from metadata

Press `n` and type a pattern. A live preview shows the new name of each book.

```
{author} - {series} {index} - {title}    ->  Gu Zhen Ren - Reverend Insanity 01 - Vol. 1.epub
{title}[ by {author}]                    ->  Shadow Slave.epub (no author, so "[ by {author}]" is dropped)
```

The fields are `{title}`, `{author}`, `{authors}`, `{series}`, `{index}` (the number in the
series, with a leading zero) and `{year}`. Parts that would be empty are dropped: a part between
" - " with no value, and a `[text]` part whose field is empty. Sift also removes website names
from titles, and replaces characters that file names can't contain. If the new name already
belongs to another file, Sift adds a number, as in `Book (2).epub`. The original in `old/` is
renamed to match. Tick "rename after cleaning" to rename each book when you clean it.

### Settings (`s`)

Your settings are saved in `~/.config/sift/settings.json`. Sift uses them to fill in every
dialog, and for unattended cleaning. They cover the output format (or asking each time), page
structure repair, copying to the Kobo, sending as KEPUB, ejecting, the folder on the Kobo, the
rename pattern and renaming after cleaning, spelling on or off, the language, the jargon
threshold, saving scans, and the colour theme. Options you give on the command line take priority
over your settings.

### Themes

The default theme is **galaxy**. Sift comes with five dark themes from
[Posting](https://posting.sh), listed first: **galaxy** (purple and pink on deep blue),
**lantern** (warm amber), **aurora** (mint and violet), **midnight-ember** (orange on near
black) and **neon-reef** (teal and coral). Textual's 21 built-in themes (nord, gruvbox, dracula,
catppuccin, solarized, the light ones...) are there too.

Pick a theme in Settings (`s`). The screen changes as you move through the list, so you can see
each theme, and Cancel brings back the one you had. A theme you pick with Ctrl+P > "Change theme"
is saved too.

To make your own, write it in `~/.config/sift/themes.toml`. Settings > **Create example** writes
a starter file with two themes:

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

The colours you can set are `primary`, `secondary`, `accent`, `foreground`, `background`,
`surface`, `panel`, `boost`, `success`, `warning` and `error`. After editing the file, press
**Reload** in Settings. `sift --themes` lists every theme and points out mistakes in the file.
`sift --theme nord` uses a theme for one run without saving it.

### HTML chapters

EPUB chapters are supposed to be XHTML, a strict form of HTML in which every tag must be closed.
Some books, often scraped ones, contain loose HTML instead, with things like `<br>`, a `<p>`
without its `</p>`, or `&nbsp;`. Sift reads these chapters and checks them like any other. A
chapter you don't change is copied exactly as it was. A chapter you do change is written in the
format the book declares for it, adjusted for your output format:

| The book declares the chapter as | EPUB output | KEPUB output |
| --- | --- | --- |
| XHTML (`application/xhtml+xml`, the usual case) | XHTML (a broken chapter comes out valid) | XHTML |
| HTML (`text/html`) | HTML, like the original | XHTML, declared as XHTML (Kobo needs it) |

File names stay the same (a `.html` chapter keeps its `.html` name), so links between chapters
keep working. Ticking "Also repair page structure" rewrites every HTML chapter as XHTML, whether
you changed it or not.

### Saved scans

The first scan of a big book takes a while, about a minute for 5 million words. Sift saves the
result, so opening the same book again takes seconds, and your ticks and typed fixes are still
there. Sift scans from scratch when the book has changed, when you use other scan settings, or
after you update Sift. Saved scans are kept in `~/.cache/sift/scans`, up to the 30 most recent.
`--no-cache` scans again, `--clear-cache` deletes them all, and you can turn saving off in
Settings.

### Split into volumes

Very long web novels are slow to open and page through on an e-reader. Press `v` in the library
to split one into volumes. The dialog lists every chapter with its number. Type one volume per
line:

```
1-500: Demon Never Changes      a range, with an optional volume name
501-1000
1001-                           from chapter 1001 to the end
```

You can also type `every 500` to get volumes of 500 chapters each. Pressing Enter on a chapter
in the list types its number for you. A live preview shows each volume, or explains what is wrong
with the ranges. Gaps between ranges are allowed (with a warning), so you can also pull out just
the chapters you want.

- Sift takes chapter numbers from the chapter titles ("Chapter 12", "12: Title") when the book
  numbers its chapters consistently. Otherwise it numbers them 1, 2, 3 in reading order.
  `--chapters` shows which numbering it used.
- The cover and any other pages before chapter 1 go into every volume. Unnumbered pages after
  that, such as side stories, stay with the chapter just before them.
- Each volume gets its own title, from the pattern `{title} Vol. {n}` (you can also use
  `{first}`, `{last}` and `{name}`). The book's title becomes the series name, and each volume
  gets its number in the series and its own identifier, so e-readers treat the volumes as separate
  books. Sift also updates each volume's table of contents and the links between chapters, and
  drops images a volume doesn't use.
- In the library, the volumes (`Book Vol. 1.epub` and so on) take the book's place, and the book
  moves to `old/`.

From the shell, the volumes are written next to the book, and the book stays as it is:

```bash
sift book.epub --chapters                       # list chapters and their numbers
sift book.epub --split "1-500, 501-1000, 1001-"
sift book.epub --split "every 400" --split-title "{title} Part {n}"
```

### Send to Kobo

Plug in your Kobo and tap **Connect** on its screen. There are two ways to send books:

- Press `k` in the library and choose **Send as KEPUB** (recommended) or **Send as EPUB**.
  "Eject the Kobo when done" is ticked to begin with.
- Tick **Copy to (your Kobo) and eject it** in the final dialog after reviewing fixes, or in the
  `b` dialog. The box appears while a Kobo is connected. With "Send as KEPUB" on in Settings (it
  is on by default), the box says **as KEPUB**, and the Kobo gets a KEPUB copy even if you saved
  the book as EPUB.

The Kobo's storage uses the FAT file system, which can't store some characters in file names
(`: ? * " < > |`). Sift replaces them in the name it uses on the Kobo, so `Re:Zero.epub` arrives
as `Re-Zero.epub`.

When the book is already on the Kobo, Sift replaces that copy in place, which keeps your reading
position. It decides like this:

1. A file with the same name, in any folder on the Kobo, is replaced. If its title, authors or
   place in a series show that it is a different book ("Volume 1.epub" from another series), it
   stays, and the new book gets a name of its own.
2. A file with a different name but the same title, authors and place in a series is the same
   book under another name. Sift replaces it with the new copy, as long as you haven't started
   reading it. If you have, or if Sift can't tell, both stay and Sift tells you. This is the one case where Sift
   deletes a file you already had: an unread second copy of the same book, on the Kobo.
3. Books without a real title or author are only matched by file name. If the book you are
   sending is itself stored on the Kobo, Sift leaves that file as it is.

New books go into the **Folder on the Kobo** from Settings (or the top of the drive if that
setting is empty), named with your rename pattern if you have one.

Sift finds the Kobo by looking for the hidden `.kobo` folder on a connected drive, on Linux,
macOS and Windows. To eject it, Sift uses `udisksctl`, `gio` or `umount` on Linux, `diskutil` on
macOS and Explorer on Windows. If your Kobo is mounted somewhere unusual, set
`SIFT_KOBO=/path/to/kobo`.

### Fonts for your Kobo (`f`)

Press `f`, choose the folder where you keep fonts (Sift remembers it), and pick a font family.
Sift reads `.ttf`, `.otf`, `.woff` and `.woff2` files, also inside `.zip` downloads from Google
Fonts or a type foundry, and groups them into families. The right side of the screen lists the
fonts already on the Kobo.

| Key | Action |
| --- | --- |
| `i` | Install the highlighted family on the Kobo |
| `d` | Remove the highlighted family from the Kobo (asks first) |
| `c` / `r` | Change the fonts folder / read everything again |

What Sift does when it installs a family:

- **It picks the four styles a Kobo uses:** Regular, Italic, Bold and Bold Italic. In a family
  with many weights it takes weight 400 for Regular and 700 for Bold. The Bold slots only get
  fonts that really are bold.
- **It turns variable fonts into static ones.** A variable font is a single file that holds every
  weight, and Google Fonts has many of them. The Kobo needs a separate file for each style, so
  Sift makes the four files from the variable one.
- **It applies the Kobo fix** (on by default; there is a checkbox for it, and a setting):
  - It adds an old-style `kern` table. Kerning is the small spacing adjustment between letter
    pairs such as "AV" or "To". Modern fonts keep it in a table called GPOS, which the Kobo's
    KEPUB renderer ignores, so those letters sit too far apart in KEPUB books. Sift copies up to
    10,000 pairs into a `kern` table, plain letters and punctuation first.
  - It renames the family to "KF ..." (a convention from the ebook-fonts project). The fixed
    fonts can then sit next to the originals and the Kobo's own fonts without a name clash.
  - It spells out numbers in the name ("Source Serif 4" becomes "KF Source Serif Four"),
    because the Kobo hides fonts with digits in their name.
- The fonts go to the `fonts` folder on the Kobo, which Sift creates if needed. An older version
  of the same family is replaced. Restart the Kobo after replacing a font so it picks up the new
  files.

From the shell:

```bash
sift --fonts ~/Downloads/Literata.zip             # check a font: styles, kerning, notes
sift --fonts ~/Fonts --to-kobo                    # install every family in a folder
sift --fonts Lora.zip --out ~/kobo-fonts          # just write the Kobo-ready files
sift --fonts Lora.zip --to-kobo --no-kobo-fix     # copy without the fix
sift --kobo-fonts                                 # what's on the Kobo
```

### The review screen

The left box lists everything Sift found, grouped first by section and then by check. Each line
starts with a count, as in "15,155× Ellipsis normalization". Groups with ticked fixes come first,
then the suggestions. Open a group to see every place it occurs, named by chapter and paragraph
("Ch. 12 ¶4"). The right box previews the highlighted change inside its paragraph, with the text
it removes and the text it adds in their own colours. The line above the footer counts the fixes
that will be applied.

Two kinds of finding are gathered into one line each to keep the list short. A book that uses
straight quotes gets a single line that changes them all to curly quotes. A chapter that
misspells words on purpose (a narrator like Charlie in Flowers for Algernon) gets one group for
all of its words, so you can deal with them in one step.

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
| `q` or Quit | Leave the book as it was (asks first if you changed any ticks) |

![The Apply dialog: save the cleaned book as EPUB or as KEPUB for a Kobo](assets/screenshots/apply.svg)

## Development

```bash
uv sync --all-extras          # exact versions from uv.lock (or: pip install -e ".[dev,hunspell]")
uv run pytest                 # about 500 tests, under a minute (tests/README.md is the test plan)
uv run ruff check . && uv run ruff format .
uv run python assets/screenshots/make_screenshots.py   # redo the screenshots above (a made-up library)
```

With Nix, `nix develop` (or `direnv allow`) gives you a shell with Python and every dependency,
pytest, ruff, epubcheck, kepubify, and a `sift` command that runs the code in `src/`. `nix flake
check` builds the package, runs the tests and lints the code. [CLAUDE.md](CLAUDE.md) describes the
module layout, the rules for changes, and the details that tend to surprise people.

### How it works

```
EpubBook.load()   book.py     read the ZIP, parse chapters, build Paragraphs
scan()            scan.py     each checker: prepare(book) once, then check(paragraph) -> Findings
group_issues()    scan.py     Issues grouped by (checker, key), sorted into sections
ReviewScreen      tui/        you tick issues, then pick EPUB/KEPUB (+ page-structure repair)
apply_fixes()     apply.py    text edits, then zero-width stripping, then block edits
write_epub()      writer.py   or make_kepub() in kepub.py; writes a temp file, validates, renames
```

`session.py` holds every step except the review itself (cleaning, metadata, splitting, sending to
the Kobo, batches) as plain functions. The command line, the library app and the tests all call
these same functions. Each one returns a `Report`, which is a message with its level, and the
caller decides how to show it.

The key idea is the text map. In HTML, the text of one paragraph is often spread over several
nodes. For example, `<p>He said <em>no</em> twice.</p>` keeps "He said " in `p.text`, "no" in
`em.text` and " twice." in `em.tail`. `book.py` joins these pieces into one string per paragraph
and records which node each piece came from. Checkers search that plain string and report each
problem as character offsets. `apply.py` then writes every changed character back into the node
it came from, so the tags around the text stay exactly as they were.

When two findings overlap, the checker with the higher `priority` wins. For example, a
"misspelling" inside a watermark that is about to be deleted is dropped. Fixes that might be
deliberate start unticked, and `--auto` applies exactly the fixes the review screen would have
ticked.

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

`RegexChecker` runs `rx` over `para.visible`, which is the paragraph's text with stray zero-width
characters taken out. For anything more complex, subclass `Checker` and yield `Finding`s from
`check(para)`, and use `prepare(book, cfg)` for statistics about the whole book. Set
`default_selected = False` if the fix could be deliberate, so it starts unticked, and
`languages = {"en"}` if it only makes sense in some languages. Every new check needs two tests:
one that it finds the problem, and a "red herring", similar text that it must leave as it is.

### Testing against real books

Real books always turn up cases the tests missed. So compare Sift's report on a few real books
before and after a change, and check the output with EPUBCheck:

```bash
git stash && sift book.epub --report-only > before.txt && git stash pop
sift book.epub --report-only > after.txt
diff before.txt after.txt                 # every difference should be intended
java -jar epubcheck.jar book.fixed.epub   # must not add errors
```

When a real book shows a false positive (something flagged that isn't a mistake), copy the
smallest piece of text that triggers it into a sample in `tests/support/samples.py`, and add a
test that checks it stays unflagged.

### Security

Books come from the internet, so Sift treats every book as untrusted input that may have been
built to cause harm:

- **XML tricks.** Every XML parse goes through `book.xml_parser()`, which turns off entity
  expansion, DTD loading and network access. (CVE-2026-41066 showed that lxml's defaults could
  read local files.) Unknown entities are read as plain text, so a "billion laughs" file, whose
  entities expand into each other until memory runs out, has nothing to expand. Loose-HTML
  chapters are read with lxml's HTML parser with network access off, and rebuilt element by
  element.
- **ZIP tricks.** Sift reads the files inside a book straight into memory and writes nothing to
  disk, so a path like `../../.bashrc` inside a book has nowhere to go. Books that would expand
  to more than 1.5 GB are refused, and so are DRM-encrypted books. Font files over 30 MB are
  skipped.
- **Font names.** The file names of installed fonts keep only letters, digits, `-` and `_`.
- **Your files.** Output is written to a temp file first and then moved into place, and
  originals move to `old/`.
- **Slow rules.** Rules that can take a very long time to match, like `(a+)+`, get a warning.

`tests/security/test_untrusted_books.py` checks these parser settings against booby-trapped books.

Each minimum version in `pyproject.toml` is a security floor: the oldest release with no known
vulnerability, with the CVE in a comment. Check before lowering one. A few packages Sift doesn't
import itself get floors too (pygments, markdown-it-py, and the grammar extra's network stack).
pip keeps an old copy that is already installed unless something asks for a newer one, and the
floor is that request.

Development and CI use `uv.lock`, which pins exact versions with hashes. CI runs pip-audit on
every push and every Monday. Dependabot opens pull requests for updates, and a weekly job moves
`flake.lock` to the newest nixpkgs. GitHub Actions are pinned to commit hashes, so a moved tag
can't change what runs.

```bash
uv export --locked --all-extras --no-emit-project --format requirements-txt > locked.txt
uvx pip-audit -r locked.txt --require-hashes --disable-pip   # audit the locked versions
uv lock --upgrade && uv run pytest                           # move everything to the newest
```

When a new CVE comes out:

1. Raise the minimum in `pyproject.toml`, with the CVE in a comment, and run `uv lock`.
2. If `flake.nix` doesn't list the package yet, add it to the matching list there.
3. Run the tests and `nix flake check`. That check fails when nixpkgs has a version older than a
   floor. Until nixpkgs catches up, add a `securityUpdates` entry in `flake.nix` (the urllib3 and
   lxml entries show how). Each entry switches itself off once nixpkgs has the fix.

kepubify, EPUBCheck and Java are separate programs, so keep them updated with your package
manager. `--lt-public` sends your book's text to languagetool.org. For private books, use
`--lt-remote` with your own server.

## Credits

The look of the app (rounded titled boxes that light up when focused, one-line controls, slim
scrollbars) and the five default themes come from [Posting](https://posting.sh) by Darren
Burns: galaxy and aurora from Posting (Apache 2.0), lantern, midnight-ember and neon-reef from
its [Terma](https://github.com/darrenburns/terma) themes (MIT). The interface is built with
[Textual](https://textual.textualize.io).
