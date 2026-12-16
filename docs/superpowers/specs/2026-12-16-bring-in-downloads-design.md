# Bring in downloads: design

## Intent

Web novels get downloaded again and again as new chapters come out. Today each newer download means
pressing `d` on the right library book and picking the file by hand, and a new story means copying it
into the library and cleaning it. One key should do this for everything in the downloads folder: tell
newer downloads of books you have from new books, clean each the right way, and put them in the library.

## Goals

- `i` in the library ("bring in downloads") lists the EPUBs in your downloads folder, sorted:
  - **newer download of a library book**: cleaned with the decisions of that book's last clean
    (as `d` does); it replaces the library book, which moves to `old/`;
  - **a story you have only in `old/`** (you split it into volumes and the whole book went to `old/`):
    cleaned with the decisions of its last clean, found in `old/`, and added as a new book;
    the volumes stay as they are (split again with `v` if you want);
  - **new book**: cleaned with your default fixes (as `b` does), added to the library.
- You see every match before anything happens, can untick any row, then confirm.
- Cleaning runs in the background like batch cleaning (`b`), with a progress bar, Esc to stop, and a
  report per book at the end.
- Each download that was brought in moves to the library's `old/`, so the downloads folder empties and
  a download is never brought in twice.

## Non-goals

- No watching: nothing happens until you press `i` (an automatic watcher was considered and dropped).
- No sending: the reader is never touched; `k` sends as now.
- No rebuilding of volumes after a newer download of a split story.
- No command-line flag for now.

## Anti-goals (a failure even if it works)

- A library book replaced by a download of another story.
- A download or library book lost: originals are only ever moved to `old/`, never deleted or overwritten.
- A half-finished download cleaned as if complete.
- The review screen or a dialog popping up during the run.

## Constraints

- All CLAUDE.md rules. In particular: the flow lives in `session.py` (the screen only asks and shows),
  library changes run inside `locks.folder_lock`, book names in the UI via `shown_name` / `with_format`
  wrapped in `Text`, the footer fits 80 columns (`i` is `show=False`, listed in `?` help).
- The next `i` or `d` on a book must find the change log of this clean (`session.find_log`).
- A library book that changed after the dialog opened is not replaced (`file_stamp` check, as in join).

## Approaches

1. **Watch the folder on a timer while the library is open.** Cleans new downloads unasked, catches up
   on opening. Dropped: you wanted to trigger it yourself.
2. **Watch with OS file events** (inotify via a new dependency). Dropped with 1, and it adds a dependency.
3. **A manual trigger (picked).** A key lists what it found; you confirm. No timers, no half-written
   files waited on: anything that doesn't open as an EPUB is listed as skipped. Matches are shown before
   anything is replaced, which is the risky part.

For a story you split (only its volumes in the library), three options were weighed: bring it in as a
new book with default fixes; bring it in as the whole book cleaned with the decisions found in `old/`
(picked); or also rebuild the volumes (much bigger, and replaces volumes you may be reading).

## Decided

- **Folder**: a new setting `downloads_folder` in Settings, empty meaning `~/Downloads`. It must not be
  the library folder or inside it (Settings refuses, like the send folder check).
- **What counts**: files directly in the folder (not subfolders) ending `.epub` (so `.kepub.epub` too),
  not hidden. `.part` / `.crdownload` files never end in `.epub`. A file that doesn't open as an EPUB is
  listed as skipped ("doesn't open as an EPUB: still downloading?").
- **Matching** uses the same test as sending to the reader (`device/reader._book_key`): same title, real
  authors and series place, accent- and case-folded; placeholders don't count. Library books are matched
  first (their metadata is already cached by `list_books`), then originals in `old/` that have a change log.
- **Safety net**: `update_from` already refuses a download that shares no paragraph with the last clean
  ("is it the same story?"). That download fails, stays in the folder, and the report says why.
- **Format**: updates keep the format of the book they replace; new books (including ones cleaned with
  decisions from `old/`) use the EPUB / KEPUB buttons of the dialog, as batch does.
- **Dialog options** as in the batch dialog: "Also repair page structure", and "Rename: pattern" when a
  pattern is set. Defaults from settings.

## Left to the builder (with the calls made)

- **Call**: a library book matched by two or more downloads: the newest download is ticked, older ones
  are listed unticked ("older download of the same book").
- **Call**: a download matching two or more library books is listed unticked with "matches N books; use d
  on the right one".
- **Call**: a library book with no change log (never cleaned with Sift) still gets replaced, with default
  fixes; the row says "no earlier clean to repeat".
- **Call**: a new book is moved from the downloads folder into the library first, then cleaned like a
  batch book (its original then lands in `old/` with the change log, as any library clean).
- **Call**: for an update, the cleaned book takes the library book's place (that book to `old/`) and the
  download moves to `old/` too, with the change log placed so `find_log` finds it on the next update.
- **Call**: when nothing is found, a note says so ("No EPUBs in ~/Downloads") instead of an empty dialog.
- How matches are computed and stored (a `session` function returning rows the dialog shows), the dialog
  layout, and moving `_book_key` somewhere both `device/` and `session` can import.

## Tests (beyond the usual)

- Sorting: an update, a story found only in `old/`, a new book, a broken file, two downloads of one book.
- Red herrings: same title by another author is a new book; a volume's title doesn't match the whole book.
- The run: an update replaces the book and repeats the last decisions; bringing in the same story twice
  repeats this clean's decisions (the log is found); a failing book leaves its download in place; a
  library book changed meanwhile is not replaced.
- The UI: `i`, untick a row, confirm, books listed, downloads in `old/`.
