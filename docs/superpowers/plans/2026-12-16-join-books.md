# Joining Books Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Join two or more EPUB/KEPUB parts of one story into one book, from the CLI (`--join`) and the library (`j`).

**Architecture:** A new `epub/join.py` plans the join (order, front matter, exact repeats, warnings) and builds
the book: a clone of part 1, with each later part's ZIP tree copied under `<part 1 OPF dir>/part{k}/` so its
relative links stay valid, merged manifest/spine/toc.ncx/nav, then `prune.remove_documents` for everything
left out. `session.py` writes it (CLI: next to part 1; library: into the folder, parts to `old/`).

**Tech Stack:** Python 3.13, lxml (always via `book.xml_parser()` / `book.parse_xml`), Textual, pytest.

**Spec:** `docs/superpowers/specs/2026-12-16-join-books-design.md`

## Global Constraints

- Never write over or delete a user's file; parts move to `old/` only after the joined book was written (`unique_path`, `folder_lock`).
- Every XML parse of book content goes through `book.parse_xml` / `book.get_doc` / `book.xml_parser()`.
- `epub/` never imports `clean/`, `checkers/`, `files/` or `session`.
- No em dash characters anywhere; comments and docstrings one line, at most 3.
- UI text wraps book titles in `rich.text.Text(...)`; name books with `shown_name` / `with_format`.
- Footer must fit 80 columns: the `j` binding is `show=False`.
- Exact repeat = same text as a kept chapter, compared like `duplicate_chapter`: body text without h1-h6, squashed, casefolded, at least 500 characters (`DuplicateChapter.MIN_CHARS`).
- Tests never touch the real config, cache or Kobo (conftest already arranges it); no sleeps.

## Review Focus

1. A later part whose OPF sits in another folder (`OPS/` vs `OEBPS/`) or at the ZIP root: links must still resolve. Pinned in Task 2.
2. Both parts mark an item `cover-image` / `<meta name="cover">`: the result must have exactly one, part 1's. Pinned in Task 2.
3. Parts given in the wrong order on the command line: chapters come out in number order. Pinned in Task 1.
4. A same-numbered chapter with different text in two parts (a re-edited seam chapter): both kept, warned. Pinned in Task 1.
5. Two parts with obfuscated fonts keyed to different ids: both still decode after the join. Pinned in Task 4.

---

## File Structure

- Create `src/sift/epub/join.py`: `JoinPart`, `JoinPlan`, `JoinError`, `plan_join`, `build_joined`, helpers.
- Modify `src/sift/epub/split.py`: `_new_identifier` becomes public `new_identifier(book, seed_suffix)` (shared).
- Modify `src/sift/epub/obfuscation.py`: `rekey_fonts(..., only: Optional[set[str]] = None)`.
- Modify `src/sift/session.py`: `join_books`, `join_in_library`, `joined_name`.
- Modify `src/sift/files/library.py`: `replace_many_with_one`.
- Modify `src/sift/cli.py`: `--join`, `--join-title`, `join_command`.
- Create `src/sift/tui/join.py`: `JoinScreen`. Modify `src/sift/tui/library.py`: `j` binding, `action_join`.
- Tests: `tests/component/book_files/test_join.py`, `tests/system/test_join_cli_and_library.py`; helper `make_part_epub` in `tests/support/samples.py`.
- Docs: `CLAUDE.md` (layout + surprises), vault `~/Notes/Sift/Features/Joining Books.md`, `Sift Home.md` link.

---

### Task 1: Plan a join (order, front matter, repeats, warnings)

**Files:**
- Create: `src/sift/epub/join.py`
- Modify: `tests/support/samples.py` (add `make_part_epub`)
- Test: `tests/component/book_files/test_join.py`

**Interfaces:**
- Produces:
  - `class JoinError(ValueError)` (message for the user).
  - `@dataclass class JoinPart: path: Path; book: EpubBook; contents: Contents; cover_page: Optional[str]; cover_image: Optional[str]; keep: list[Chapter]; title: str; authors: list[str]`
    (`cover_page`: a front-matter spine file that shows the cover, None if none; `cover_image`: ZIP path of the cover image; `keep`: chapters after dropping repeats).
  - `@dataclass class JoinPlan: parts: list[JoinPart]; repeats: list[str]; warnings: list[str]; title: str`
    (`repeats`: labels of chapters left out, e.g. "Chapter 498"; `title`: proposed title).
  - `def chapter_key(book: EpubBook, hrefs: list[str]) -> Optional[bytes]` (blake2b digest_size=16; None under 500 chars).
  - `def plan_join(paths: list[Path]) -> JoinPlan` (raises `JoinError` for fewer than 2 parts; `EpubError` passes through).
- Test helper: `make_part_epub(path, first: int, last: int, *, title="Long Road", series="", series_index="", opf_dir="OEBPS", css="p{margin:0}", cover=True, cover_page=True, uid="urn:uuid:part", text=None, epub=3) -> Path`:
  chapters `first..last` at `<opf_dir>/Text/c{n}.xhtml` titled `Chapter {n}: Part {n}`, body text unique per n
  (600+ characters, e.g. repeated `f"Chapter {n} words. "`) unless `text` maps n to a body; `Styles/s.css` = css;
  `Images/cover.jpg` (+ `Text/cover.xhtml` if cover_page) marked `cover-image`; an `Info.xhtml` front page;
  EPUB 3 with nav + toc.ncx (`epub=2`: version 2.0, toc.ncx only, no `properties`). Reuse `HEAD`, `TAIL`, `JPEG`, `CONTAINER` (CONTAINER must point at `<opf_dir>/content.opf`; add a parameter if it is fixed).

- [ ] **Step 1: Write the failing tests**

```python
def test_parts_are_ordered_by_chapter_number(tmp_path):
    a = make_part_epub(tmp_path / "b.epub", 6, 10)
    b = make_part_epub(tmp_path / "a.epub", 1, 5)
    plan = plan_join([a, b])
    assert [p.path.name for p in plan.parts] == ["a.epub", "b.epub"]


def test_exact_repeats_at_the_seam_are_left_out(tmp_path):
    a = make_part_epub(tmp_path / "a.epub", 1, 5)
    b = make_part_epub(tmp_path / "b.epub", 4, 8)  # 4 and 5 again, same text
    plan = plan_join([a, b])
    assert [c.number for c in plan.parts[1].keep] == [6, 7, 8]
    assert plan.repeats == ["Chapter 4: Part 4", "Chapter 5: Part 5"]


def test_same_number_with_different_text_is_kept_and_warned(tmp_path):
    a = make_part_epub(tmp_path / "a.epub", 1, 5)
    b = make_part_epub(tmp_path / "b.epub", 5, 8, text={5: "<p>" + "Edited later. " * 60 + "</p>"})
    plan = plan_join([a, b])
    assert [c.number for c in plan.parts[1].keep] == [5, 6, 7, 8]
    assert any("Chapter 5" in w and "different text" in w for w in plan.warnings)


def test_red_herring_alike_titles_different_text_are_not_repeats(tmp_path):
    a = make_part_epub(tmp_path / "a.epub", 1, 3)
    b = make_part_epub(tmp_path / "b.epub", 4, 6)
    assert plan_join([a, b]).repeats == []


def test_gap_between_parts_is_warned(tmp_path):
    plan = plan_join([make_part_epub(tmp_path / "a.epub", 1, 5), make_part_epub(tmp_path / "b.epub", 9, 12)])
    assert any("6-8" in w for w in plan.warnings)


def test_unnumbered_parts_keep_the_given_order_with_a_warning(tmp_path):
    ...
    # parts built with chapter titles without numbers: order as given, warning mentions "order"


def test_title_comes_from_a_shared_series(tmp_path):
    a = make_part_epub(tmp_path / "a.epub", 1, 5, title="Long Road Vol. 1", series="Long Road", series_index="1")
    b = make_part_epub(tmp_path / "b.epub", 6, 9, title="Long Road Vol. 2", series="Long Road", series_index="2")
    assert plan_join([a, b]).title == "Long Road"


def test_different_authors_are_warned(tmp_path): ...


def test_fewer_than_two_parts_is_refused(tmp_path):
    with pytest.raises(JoinError):
        plan_join([make_part_epub(tmp_path / "a.epub", 1, 5)])
```

- [ ] **Step 2: Run to verify they fail**

Run: `pytest tests/component/book_files/test_join.py -q -p no:randomly`
Expected: FAIL / ImportError for `sift.epub.join`.

- [ ] **Step 3: Implement `chapter_key` and `plan_join` in `src/sift/epub/join.py`**

- `chapter_key`: parse each href with `book.get_doc`, take text nodes of `body` not inside h1-h6 (`local()` from `xmlutil`), `squash(...).casefold()`, join with spaces.
- `plan_join`: open each path (`EpubBook`), `read_contents`, metadata via `read_metadata`. Order: by `contents.chapters[0].number` when every part is `numbered`, else as given plus a warning ("parts have no chapter numbers; joined in the order given"). Cover: `cover_item(book)` from `metadata.py` for the image; the cover page is the first `front` file whose markup references that image (or whose name contains "cover"). Walk parts in order keeping a `seen: dict[bytes, str]` of kept keys and `by_number: dict[int, bytes]`; a chapter whose key is in `seen` goes to `repeats`; a kept chapter whose number is in `by_number` with another key adds the warning `f"Chapter {n} is in {part} and {other} with different text; both kept"`. Gaps: compare each part's first kept number with the previous part's last (`f"Chapters {a}-{b} are missing between {p} and {q}"`). Authors: warn when the lowercase author sets differ. Title: the shared `series` if every part has the same non-empty series, else part 1's title.

- [ ] **Step 4: Run to verify they pass**

Run: `pytest tests/component/book_files/test_join.py -q`
Expected: all pass.

- [ ] **Step 5: Commit** `git commit -m "Join: plan the order, repeats and warnings for several parts"`

---

### Task 2: Build the joined package (files, manifest, spine, covers)

**Files:**
- Modify: `src/sift/epub/join.py`
- Test: `tests/component/book_files/test_join.py`

**Interfaces:**
- Consumes: `JoinPlan`, `JoinPart` (Task 1); `prune.remove_documents`, `prune.missing_targets`, `prune.resolve`.
- Produces: `def build_joined(plan: JoinPlan) -> EpubBook` (contents lists come in Task 3, id/fonts/metadata in Task 4; this task leaves them as part 1's), `def part_path(k: int, zip_path: str, base_opf_dir: str) -> str` returning `posixpath.join(base_opf_dir, f"part{k}", zip_path)`, and `EpubBook.refresh_package(self) -> None` in `book.py` (re-reads spine, media types and toc files after the OPF was edited).

- [ ] **Step 1: Write the failing tests**

```python
def test_colliding_files_keep_their_own_styles_and_links(tmp_path):
    a = make_part_epub(tmp_path / "a.epub", 1, 3, css="p{color:red}")
    b = make_part_epub(tmp_path / "b.epub", 4, 6, css="p{color:blue}")
    book = build_joined(plan_join([a, b]))
    assert book.data["OEBPS/Styles/s.css"] == b"p{color:red}"
    assert book.data["OEBPS/part2/OEBPS/Styles/s.css"] == b"p{color:blue}"
    assert missing_targets(book) == {}
    assert [posixpath.basename(h) for h in book.spine if "c" in posixpath.basename(h)][-3:] == [
        "c4.xhtml",
        "c5.xhtml",
        "c6.xhtml",
    ]


def test_a_part_with_its_package_in_another_folder_still_links(tmp_path):
    a = make_part_epub(tmp_path / "a.epub", 1, 3)
    b = make_part_epub(tmp_path / "b.epub", 4, 6, opf_dir="OPS")
    assert missing_targets(build_joined(plan_join([a, b]))) == {}


def test_later_covers_stay_before_their_part_and_the_book_has_one_cover(tmp_path):
    a, b = make_part_epub(tmp_path / "a.epub", 1, 3), make_part_epub(tmp_path / "b.epub", 4, 6)
    book = build_joined(plan_join([a, b]))
    i = book.spine.index("OEBPS/part2/OEBPS/Text/cover.xhtml")
    assert book.spine[i + 1].endswith("Text/c4.xhtml")
    opf = book.opf_doc().tree.getroot()
    assert len([e for e in opf.iter("{*}item") if "cover-image" in (e.get("properties") or "")]) == 1


def test_an_image_only_cover_gets_a_page(tmp_path):
    b = make_part_epub(tmp_path / "b.epub", 4, 6, cover_page=False)
    book = build_joined(plan_join([make_part_epub(tmp_path / "a.epub", 1, 3), b]))
    page = next(h for h in book.spine if "part2" in h and "cover" in h)
    assert b"cover.jpg" in book.data[page]


def test_epub2_and_epub3_parts_join_either_way(tmp_path):
    e2, e3 = make_part_epub(tmp_path / "a.epub", 1, 3, epub=2), make_part_epub(tmp_path / "b.epub", 4, 6)
    for parts in ([e2, e3], [e3.rename(tmp_path / "c.epub"), e2]):  # EPUB 2 base drops EPUB 3-only properties
        book = build_joined(plan_join(parts))
        assert missing_targets(book) == {}
        if book.epub_version.startswith("2"):
            assert b'properties="' not in book.entry_bytes(book.opf_path)


def test_left_out_pages_and_repeats_are_gone(tmp_path):
    a, b = make_part_epub(tmp_path / "a.epub", 1, 5), make_part_epub(tmp_path / "b.epub", 4, 8)
    book = build_joined(plan_join([a, b]))
    assert not any("part2" in h and ("Info" in h or h.endswith(("c4.xhtml", "c5.xhtml"))) for h in book.spine)
```

- [ ] **Step 2: Run to verify they fail** (`pytest tests/component/book_files/test_join.py -q -k "colliding or folder or cover or left_out"`; expect ImportError on `build_joined`).

- [ ] **Step 3: Implement `build_joined` (package part)**

Start from `plan.parts[0].book.clone()`. For each later part k (2-based): copy every ZIP entry except `mimetype`, `META-INF/*`, its OPF, toc.ncx files and nav page to `part_path(k, name, base_dir)` with `set_entry`. Append its manifest items (deep copies) to the base manifest with `id` prefixed `p{k}-` (also `fallback`, `media-overlay`), `href` = path relative to the base OPF dir, `cover-image` removed from `properties` (drop an empty `properties`); skip its OPF/ncx/nav items. Append its spine itemrefs (idref prefixed) in order. Its `<meta name="cover">` is not copied. For an image-only cover, add `part{k}/cover.xhtml` (XHTML page with one `<img>` of the image, `alt` = part title) as a manifest item and spine entry before its first chapter. Then rebuild `book.spine`, `book.media_types` and `book.toc_docs` the way `EpubBook.__init__` does (factor `EpubBook._spine()` so it can be called again: add `def refresh_package(self) -> None` in `book.py` that re-reads `self.opf` from the dirty opf doc and calls `_spine()`). Finally `remove_documents(book, left_out)` where `left_out` = later parts' front-matter files except the cover page, and their repeated chapters' files (mapped paths).

- [ ] **Step 4: Run to verify they pass** (`pytest tests/component/book_files/test_join.py -q`; all pass).

- [ ] **Step 5: Commit** `git commit -m "Join: build one package from several parts, each in its own folder"`

---

### Task 3: One contents list (toc.ncx and nav)

**Files:** Modify `src/sift/epub/join.py`; Test `tests/component/book_files/test_join.py`

**Interfaces:**
- Consumes: Task 2's mapped paths (`part_path`).
- Produces: `def merge_contents(book: EpubBook, part: JoinPart, k: int, cover_href: Optional[str]) -> None`, called by `build_joined` for each later part before `remove_documents`.

- [ ] **Step 1: Write the failing tests**

```python
def test_contents_list_every_chapter_once_with_a_cover_entry_per_part(tmp_path):
    a, b = make_part_epub(tmp_path / "a.epub", 1, 5), make_part_epub(tmp_path / "b.epub", 4, 8, title="Long Road 2")
    book = build_joined(plan_join([a, b]))
    ncx = book.get_doc("OEBPS/toc.ncx").tree.getroot()
    labels = [t.text for t in ncx.iter("{*}text")][1:]  # after docTitle
    assert labels.count("Chapter 4: Part 4") == 1 and "Chapter 8: Part 8" in labels
    assert labels.index("Long Road 2") == labels.index("Chapter 6: Part 6") - 1
    orders = [int(p.get("playOrder")) for p in ncx.iter("{*}navPoint")]
    assert orders == list(range(1, len(orders) + 1))
    nav = book.get_doc(book.nav_href).tree.getroot()
    assert "Chapter 8: Part 8" in "".join(nav.itertext())
    assert missing_targets(book) == {}
```

- [ ] **Step 2: Run to verify it fails.**

- [ ] **Step 3: Implement `merge_contents`**

For the part's toc.ncx (if base has one): deep-copy its top-level `navPoint`s into the base `navMap`, rewriting each `content@src` (resolve against the part's ncx folder with `prune.resolve`, map with `part_path`, make relative to the base ncx folder) and prefixing `id` with `p{k}-`; before them insert a navPoint labelled `part.title` pointing at `cover_href`. Same for the base nav page's `nav[epub:type=toc] > ol`: copy the part's `li`s with rewritten `a@href` and a leading cover `li`. Mark docs dirty. playOrder renumbering is left to `remove_documents` (it renumbers); call a renumber helper from prune if nothing is removed (make `_fix_ncx`'s renumbering a public `renumber_play_order(doc)`).

- [ ] **Step 4: Run to verify it passes.** - [ ] **Step 5: Commit** `git commit -m "Join: one contents list with a cover entry for each later part"`

---

### Task 4: Identity, fonts, metadata and format

**Files:** Modify `src/sift/epub/join.py`, `src/sift/epub/split.py`, `src/sift/epub/obfuscation.py`; Test `tests/component/book_files/test_join.py` (+ existing split tests stay green)

**Interfaces:**
- Produces: `split.new_identifier(book: EpubBook, seed_suffix: str) -> str` (old `_new_identifier(book, n)` becomes `new_identifier(book, f"#volume-{n}")`, same ids as before); `rekey_fonts(book, old, new, only: Optional[set[str]] = None)`; `build_joined(plan, title: Optional[str] = None) -> EpubBook` now sets id, fonts and metadata.

- [ ] **Step 1: Write the failing tests**

```python
def test_joined_book_has_its_own_stable_id_and_no_isbn(tmp_path):
    a, b = (
        make_part_epub(tmp_path / "a.epub", 1, 3, uid="urn:uuid:a"),
        make_part_epub(tmp_path / "b.epub", 4, 6, uid="urn:uuid:b"),
    )
    one, two = build_joined(plan_join([a, b])), build_joined(plan_join([a, b]))
    assert read_metadata(one).identifier == read_metadata(two).identifier != "urn:uuid:a"


def test_title_and_series_after_joining_volumes(tmp_path):
    # parts with series "Long Road" 1 and 2 -> title "Long Road", no series, no index
    ...


def test_split_volumes_join_back_to_the_original_chapters(tmp_path):
    src = make_chapters_epub(tmp_path / "long.epub", n=12)
    book, contents = EpubBook(src), None
    contents = read_contents(book)
    vols, _ = plan_volumes("every 5", contents)
    outs = [tmp_path / f"v{v.n}.epub" for v in vols]
    write_volumes(book, contents, vols, DEFAULT_PATTERN, outs)
    joined = build_joined(plan_join(outs))
    assert [c.label for c in read_contents(joined).chapters] == [c.label for c in contents.chapters]
    assert read_metadata(joined).title == "Long Road"


def test_obfuscated_fonts_from_every_part_still_decode(tmp_path):
    # build each part with an obfuscated font (tests/support/font_samples.py makes a tiny font; obfuscate with
    # obfuscation._xor and the part's key, list it in META-INF/encryption.xml); after build_joined + write_epub,
    # de-obfuscating each font with the joined book's key gives the original bytes; encryption.xml lists both paths
    ...
```

Also in `tests/component/book_files/` (wherever split ids are tested): the existing volume-id test must still pass unchanged.

- [ ] **Step 2: Run to verify they fail.**

- [ ] **Step 3: Implement**

Seed for the joined id: `"#joined-" + "+".join(part identifiers)`. Fonts: before changing the id, take `font_keys` of each part's own book; merge each later part's `EncryptedData` elements into the base `META-INF/encryption.xml` (create it with the standard `<encryption xmlns="urn:oasis:names:tc:opendocument:xmlns:container">` root if missing) with `CipherReference@URI` mapped by `part_path`; set the id (`new_identifier`, `set_ncx_uid`); then `rekey_fonts(book, keys_k, font_keys(book), only=paths_of_part_k)` per part. Metadata: `apply_metadata(book, with_changes(meta, {...}))` with title = `title or plan.title`, `series_index` "" , and `series` "" when the title came from the series.

- [ ] **Step 4: Run to verify they pass**, plus `pytest tests -q -k "split or volume or font"`.
- [ ] **Step 5: Commit** `git commit -m "Join: a new id, re-keyed fonts and the joined title"`

---

### Task 5: Session step and `--join` on the command line

**Files:** Modify `src/sift/session.py`, `src/sift/cli.py`; Test `tests/system/test_join_cli_and_library.py`

**Interfaces:**
- Produces:
  - `session.joined_name(plan: JoinPlan) -> str`: `fit(safe_name(title), ".kepub.epub" if every part is KEPUB else ".epub")` (`safe_name` from `files.rename`).
  - `session.join_books(plan: JoinPlan, out: Path, title: Optional[str] = None) -> Report`: build + `write_epub`; `Report` text names the output, chapters, repeats left out, warnings; level "warning" when there are warnings; errors (`JoinError`, `MetadataError`, `EpubError`, `OSError`) give level "error" and nothing written.
  - CLI: `--join` (flag; takes the positional books), `--join-title TITLE`; `"join": "--join"` in `MODES`; `join_command(a) -> int` writes `unique_path(first.with_name(joined_name(plan)))`, prints repeats/warnings, report to stdout.

- [ ] **Step 1: Write the failing tests**

```python
def test_cli_join_writes_next_to_the_first_part_and_keeps_the_parts(tmp_path, capsys):
    a, b = make_part_epub(tmp_path / "a.epub", 1, 5), make_part_epub(tmp_path / "b.epub", 4, 8)
    before = {p: p.read_bytes() for p in (a, b)}
    assert main(["--join", str(b), str(a)]) == 0
    out = tmp_path / "Long Road.epub"
    assert out.is_file() and all(p.read_bytes() == d for p, d in before.items())
    assert "2 repeated chapters left out" in capsys.readouterr().out


def test_cli_join_never_overwrites(tmp_path): ...  # existing "Long Road.epub" -> "Long Road (2).epub"
def test_cli_join_with_another_mode_exits_2(tmp_path): ...  # --join --split "every 2" -> 2, nothing written
def test_cli_join_needs_two_books(tmp_path): ...  # one book -> exit 2 with a message
def test_kepub_parts_give_a_kepub(tmp_path): ...  # both parts named *.kepub.epub -> output .kepub.epub
```

- [ ] **Step 2: Run to verify they fail.** - [ ] **Step 3: Implement** (follow `split_one`; `usage_problem` checks `--join` needs 2+ existing files and rejects `--update`). - [ ] **Step 4: Run to verify they pass.**
- [ ] **Step 5: Commit** `git commit -m "Join: sift --join a.epub b.epub"`

---

### Task 6: Joining in the library (`j`)

**Files:** Modify `src/sift/files/library.py`, `src/sift/session.py`, `src/sift/tui/library.py`, `src/sift/tui/help.py` if it lists keys by hand; Create `src/sift/tui/join.py`; Test `tests/system/test_join_cli_and_library.py`

**Interfaces:**
- Produces:
  - `library.replace_many_with_one(srcs: list[Path], name: str, write: Callable[[Path], T], expects: list[tuple[int, int]]) -> tuple[Path, list[Path], T]`: write to a scratch file, then inside `folder_lock` check every src unchanged (`_check_unchanged`), move each src to `old/` (`unique_path`), move the temp to `unique_path(folder / name)`; on any `OSError` move back what was moved and remove the new file. Returns (final, archived, result).
  - `session.join_in_library(plan: JoinPlan, title: str, stamps: list[tuple[int, int]]) -> Report` ("Joined 2 books into Long Road. Parts moved to old/.").
  - `tui.join.JoinScreen(plan: JoinPlan)` -> `ModalScreen[Optional[str]]` returning the title (or None): parts in order with chapter ranges (`DataTable`), repeats and warnings, an `Input` with `plan.title`, Join / Cancel buttons; `classes="modal-body"`, book text in `Text(...)`; layout like `tui/split.py`.
  - `LibraryApp`: `Binding("j", "join", "Join", show=False, tooltip="join the marked books into one (parts of one story)")`, `action_join` (needs 2+ marked: else a warning notify), runs `join_in_library` in `run_worker(thread=True)` with `self.busy`, like `action_split`.

- [ ] **Step 1: Write the failing tests**

```python
def test_replace_many_with_one_moves_parts_to_old_and_rolls_back(tmp_path, monkeypatch):
    ...
    # success: parts in old/, joined book in folder; a failing final move: parts back, no joined file


async def test_library_join_marked_books(tmp_path):
    ...
    # using tests/support/uihelp.py: mark two parts, press j, Join -> one book listed, parts in old/


def test_join_in_library_refuses_a_part_changed_meanwhile(tmp_path): ...  # stamp mismatch -> error, nothing moved
```

- [ ] **Step 2: Run to verify they fail.** - [ ] **Step 3: Implement.** - [ ] **Step 4: Run to verify they pass.**
- [ ] **Step 5: Commit** `git commit -m "Join: j in the library joins the marked books"`

---

### Task 7: Docs and a real-book check

**Files:** `CLAUDE.md` (layout line for `epub/join.py`, `tui/join.py`; one "surprise": later parts live under `part{k}/` with their whole ZIP tree), vault `~/Notes/Sift/Features/Joining Books.md` (How it works / Why, like "Splitting into Volumes"), link from `Sift Home.md` Features; README key list if it lists keys.

- [ ] **Step 1:** Split a real library book into volumes in the scratchpad (`sift X.epub --split "every 300"`), join them back with `--join`, compare: same chapter count and text as the original (`--report-only` diff of the original vs joined shows no new findings), EPUBCheck adds no errors if `epubcheck.jar` is available.
- [ ] **Step 2:** `ruff check . --fix && ruff format . && mypy && pytest -n auto` all clean.
- [ ] **Step 3: Commit** `git commit -m "Join: docs"`
