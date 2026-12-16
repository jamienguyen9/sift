# Joining books: one story from several files (design)

## Why

Scrapers often deliver one web novel as several EPUBs: a site or tool stops at chapter 500, so the reader
downloads 1-500 and 501-1000; or volumes arrive one at a time. Readers want one book on their e-reader, with one
contents list and one place in the library. Sift already splits a huge book into volumes; joining is the reverse.
(A newer, longer download of the same story is already handled by `--update` / `d`; joining is for parts that
are separate files.)

## Goals

- Join two or more EPUB/KEPUB parts of one story into one book, in chapter order.
- Keep every part's chapters exactly as they were: markup, styles, images and internal links untouched.
- Drop chapters that are exact repeats of an earlier chapter (overlap at a seam), and say how many.
- Available in the library (mark the parts, press `j`) and on the command line (`sift --join a.epub b.epub`).
- Like every Sift flow: originals are never modified or deleted; the library moves the parts to `old/`.

## Non-goals

- Cleaning: joining only joins. The joined book is cleaned afterwards like any other (`Enter`, `b`).
- Joining unrelated books into an anthology (not refused, but no special handling of metadata for it).
- Picking between two different versions of a chapter: both stay (see Overlap).

## Anti-goals

- Losing or altering story text. A chapter is dropped only when its text is identical to one already kept.
- A joined book that EPUBCheck rejects or a reader can't open, or broken links and fonts inside a part.

## Approaches

- **A. Each part in its own folder (picked, "in a clean manner").** The first part is the base. Each later part's
  files go under a folder of their own (`part2/...`), so their relative links, stylesheets and images keep
  working with no rewriting. Only the package is built anew: manifest, spine, toc.ncx, nav.
- B. One flat set of files, renamed where names collide: every `href`, `src`, CSS `url()` and `@import` in every
  later file would need rewriting. More code, more ways to break.
- C. Rebuild from extracted text and images: loses each part's styling and markup. Ruled out.

## Design

### Order and front matter

- Parts are ordered by their first chapter number (`split.read_contents`, the same numbering `--chapters`
  shows). If any part has no chapter numbers, the order given (CLI arguments, or marking order in the library)
  is used, with a warning. The library dialog shows the order before anything is written.
- The first part keeps its front matter (cover, info pages, its own contents page); its cover stays the
  book's cover. Later parts contribute their chapters (`Contents.chapters`) and **their cover**, placed just
  before their first chapter, like volume covers in an omnibus (decided). Their info and contents pages are
  left out.
- A later part's cover is its cover page from the front matter if it has one; if it only has a cover image
  (`cover-image` property or `<meta name="cover">`), a small XHTML page showing that image is made for it.
  That page is in the spine and gets a contents entry named after the part's title (e.g. "Volume 2").

### Overlap (decided: drop exact repeats only)

- A chapter whose visible text (whitespace squashed, as `duplicate_chapter` compares) equals that of a chapter
  already kept is left out. Reported: "3 repeated chapters left out (Chapter 498-500)".
- Two chapters with the same number but different text both stay, and the report warns ("Chapter 500 is in
  part 1 and part 2 with different text; both kept").
- Gaps between parts ("Chapters 501-503 missing") are reported, as `missing_chapters` does.

### Building the joined book (`epub/join.py`)

- Start from a clone of part 1 (`EpubBook.clone()`).
- For part k >= 2, copy each kept file (chapters, plus everything they use: images, styles, fonts) under
  `<part 1's OPF folder>/part{k}/`, keeping its path relative to part k's own OPF folder, so relative links
  stay valid. Files a later part keeps but nothing kept uses are not copied (reuse `prune`'s idea of
  "used"). Its `content.opf`, `toc.ncx`, nav page and `META-INF` are never copied.
- Manifest: part k's items get ids prefixed `p{k}-` and hrefs relative to part 1's OPF folder; media types and
  properties as in part k. The spine gets part k's kept chapters in order, after part 1's.
- toc.ncx: part k's navPoints for kept chapters are appended (hrefs rewritten, playOrder renumbered); nested
  points stay nested. EPUB 3: the nav page's `toc` list gets the same entries. If part 1 lacks one of them,
  build it only if the output needs it (EPUB 2 needs toc.ncx; EPUB 3 needs nav).
- EPUB version: part 1's. A later part's EPUB 3-only manifest properties are dropped in an EPUB 2 result.
- Fonts: obfuscated fonts are keyed to their book's id. After the new id is set, re-key part 1's fonts with
  `rekey_fonts` and each later part's fonts from its own id; merge their `META-INF/encryption.xml` entries
  with the new paths.
- Metadata: part 1's, with a new identifier (uuid5 from the parts' ids, so joining again gives the same id),
  ISBNs dropped (as `_new_identifier` does for volumes; share that code), series number removed. Title: the
  series name if every part has the same series (volumes Sift split carry the original title there), else
  part 1's title; editable in the dialog / `--title`.
- Format: KEPUB if every part is KEPUB, else EPUB. Written with `write_epub` (temp file, validate, rename).

### Session, CLI and library

- `session.join_books(paths, title, out, ...) -> Report`: plan (order, repeats, warnings) and write. A separate
  `session.plan_join(paths) -> JoinPlan` gives the dialog and `--join --dry-run`-style output what it shows.
- CLI: `sift --join a.epub b.epub [c.epub ...] [--title T]` is a new entry in `cli.MODES`. It writes the joined
  book next to the first part, named from the title (`filenames.fit`), never over an existing file; prints
  the report to stdout.
- Library: `j` (`show=False`, listed in `?` and Ctrl+P) on two or more marked books opens `JoinScreen`
  (`tui/join.py`): the parts in order with chapter ranges, the repeats and warnings, an editable title, Join /
  Cancel. On Join it runs in a `WorkScreen`; inside `locks.folder_lock`, the joined book is written to the
  library folder and the parts move to `old/` only after the write succeeded (a many-to-one counterpart of
  `library.replace_with_many`, rolling back on errors).

### Tests (component, system, regression)

- Two parts with colliding names (`Text/c1.xhtml`, `Styles/style.css` with different rules): both chapters
  keep their own style and images; internal links in part 2 still resolve; EPUBCheck-clean structure
  (`prune.missing_targets` finds nothing).
- Overlap: exact repeats dropped and counted; a same-numbered chapter with different text kept with a warning
  (red herring: two different chapters titled alike must not be dropped).
- Order from chapter numbers, given in the wrong order; fallback with a warning when unnumbered.
- Joining volumes Sift split gives back the original chapters, title from the series.
- Covers: each later part's cover page (or generated page for an image-only cover) sits just before its
  first chapter, with a contents entry; the book's cover is part 1's.
- Fonts: an obfuscated font in each part still decodes after the join.
- EPUB 2 + EPUB 3 parts; KEPUB parts give a KEPUB.
- CLI: `--join` with another mode exits 2; never overwrites; library: parts in `old/`, rollback on a failed write.
- Docs: a "Joining Books" feature note in the vault, the Data Model note, CLAUDE.md layout line for `join.py`,
  the wiki's user guide.

## Calls made in writing this up (not discussed; correct if wrong)

- A later part's cover gets a contents entry named after that part's title; a part with only a cover image
  gets a generated cover page. Later parts' info and contents pages are left out.
- Parts whose authors differ are joined, with a warning in the dialog and report.
- Without chapter numbers, the order is the order shown in the library list (marks have no order).
- KEPUB only if every part is KEPUB; the library's "format: ask" setting is not asked again.
- The `j` key is hidden from the footer (like `v` Split), since the footer must fit 80 columns.

## Left to the builder

Exact report wording, dialog layout (follow `tui/split.py`), how "used" files are found for a later part,
and the `--title` flag name if it clashes.
