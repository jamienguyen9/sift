"""Joining several parts of one story into one book: order, repeats at the seams, warnings, the package."""

from __future__ import annotations

import posixpath

import pytest

from samples import make_part_epub
from sift.epub.join import JoinError, build_joined, plan_join
from sift.epub.prune import missing_targets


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
    plan = plan_join([a, b])
    assert plan.repeats == [] and plan.warnings == []


def test_gap_between_parts_is_warned(tmp_path):
    plan = plan_join([make_part_epub(tmp_path / "a.epub", 1, 5), make_part_epub(tmp_path / "b.epub", 9, 12)])
    assert any("6-8" in w for w in plan.warnings)


def test_unnumbered_parts_keep_the_given_order_with_a_warning(tmp_path):
    a = make_part_epub(tmp_path / "z.epub", 1, 3, numbered=False)
    b = make_part_epub(tmp_path / "a.epub", 4, 6, numbered=False)
    plan = plan_join([a, b])
    assert [p.path.name for p in plan.parts] == ["z.epub", "a.epub"]
    assert any("order" in w for w in plan.warnings)


def test_title_comes_from_a_shared_series(tmp_path):
    a = make_part_epub(tmp_path / "a.epub", 1, 5, title="Long Road Vol. 1", series="Long Road", series_index="1")
    b = make_part_epub(tmp_path / "b.epub", 6, 9, title="Long Road Vol. 2", series="Long Road", series_index="2")
    assert plan_join([a, b]).title == "Long Road"
    c = make_part_epub(tmp_path / "c.epub", 10, 12, title="Other Title")
    assert plan_join([a, c]).title == "Long Road Vol. 1"  # no shared series: part 1's title


def test_different_authors_are_warned(tmp_path):
    a = make_part_epub(tmp_path / "a.epub", 1, 3)
    b = make_part_epub(tmp_path / "b.epub", 4, 6, author="Someone Else")
    assert any("author" in w.lower() for w in plan_join([a, b]).warnings)


def test_fewer_than_two_parts_is_refused(tmp_path):
    with pytest.raises(JoinError):
        plan_join([make_part_epub(tmp_path / "a.epub", 1, 5)])


# Building the joined package


def chapter_files(book):
    return [posixpath.basename(h) for h in book.spine if posixpath.basename(h).startswith("c")]


def test_colliding_files_keep_their_own_styles_and_links(tmp_path):
    a = make_part_epub(tmp_path / "a.epub", 1, 3, css="p{color:red}")
    b = make_part_epub(tmp_path / "b.epub", 4, 6, css="p{color:blue}")
    book = build_joined(plan_join([a, b]))
    assert book.data["OEBPS/Styles/s.css"] == b"p{color:red}"
    assert book.data["OEBPS/part2/OEBPS/Styles/s.css"] == b"p{color:blue}"
    assert b"../Styles/s.css" in book.data["OEBPS/part2/OEBPS/Text/c4.xhtml"]  # its own style, untouched
    assert missing_targets(book) == {}
    assert [h for h in chapter_files(book) if h != "cover.xhtml"] == [f"c{n}.xhtml" for n in range(1, 7)]


def test_a_part_with_its_package_in_another_folder_still_links(tmp_path):
    a = make_part_epub(tmp_path / "a.epub", 1, 3)
    b = make_part_epub(tmp_path / "b.epub", 4, 6, opf_dir="OPS")
    book = build_joined(plan_join([a, b]))
    assert "OEBPS/part2/OPS/Text/c4.xhtml" in book.spine
    assert missing_targets(book) == {}


def test_later_covers_stay_before_their_part_and_the_book_has_one_cover(tmp_path):
    a, b = make_part_epub(tmp_path / "a.epub", 1, 3), make_part_epub(tmp_path / "b.epub", 4, 6)
    book = build_joined(plan_join([a, b]))
    i = book.spine.index("OEBPS/part2/OEBPS/Text/cover.xhtml")
    assert book.spine[i + 1].endswith("Text/c4.xhtml")
    opf = book.opf_doc().tree.getroot()
    assert len([e for e in opf.iter("{*}item") if "cover-image" in (e.get("properties") or "")]) == 1
    assert [m.get("content") for m in opf.iter("{*}meta") if m.get("name") == "cover"] == ["cov"]
    assert "OEBPS/part2/OEBPS/Images/cover.jpg" in book.data  # its cover page still shows it


def test_an_image_only_cover_gets_a_page(tmp_path):
    b = make_part_epub(tmp_path / "b.epub", 4, 6, cover_page=False)
    book = build_joined(plan_join([make_part_epub(tmp_path / "a.epub", 1, 3), b]))
    page = next(h for h in book.spine if "part2" in h and "cover" in h)
    assert book.spine[book.spine.index(page) + 1].endswith("Text/c4.xhtml")
    assert b"cover.jpg" in book.data[page]
    assert missing_targets(book) == {}


def test_epub2_and_epub3_parts_join_either_way(tmp_path):
    e2 = make_part_epub(tmp_path / "a.epub", 1, 3, epub=2)
    e3 = make_part_epub(tmp_path / "b.epub", 4, 6)
    for parts in (
        [e2, e3],
        [make_part_epub(tmp_path / "c.epub", 1, 3), make_part_epub(tmp_path / "d.epub", 4, 6, epub=2)],
    ):
        book = build_joined(plan_join(parts))
        assert missing_targets(book) == {}
        assert len(chapter_files(book)) >= 6
        if book.epub_version.startswith("2"):
            assert b"properties=" not in book.entry_bytes(book.opf_path)


def test_left_out_pages_and_repeats_are_gone(tmp_path):
    a, b = make_part_epub(tmp_path / "a.epub", 1, 5), make_part_epub(tmp_path / "b.epub", 4, 8)
    book = build_joined(plan_join([a, b]))
    later = [h for h in book.spine if "part2" in h]
    assert not any(h.endswith(("Info.xhtml", "c4.xhtml", "c5.xhtml")) for h in later)
    assert "OEBPS/part2/OEBPS/Text/c4.xhtml" not in book.data
    assert missing_targets(book) == {}


# One contents list


def ncx_labels(book):
    ncx = book.get_doc("OEBPS/toc.ncx").tree.getroot()
    return [t.text for t in ncx.iter("{*}text")][1:]  # after docTitle


def test_contents_list_every_chapter_once_with_a_cover_entry_per_part(tmp_path):
    a = make_part_epub(tmp_path / "a.epub", 1, 5)
    b = make_part_epub(tmp_path / "b.epub", 4, 8, title="Long Road 2")
    book = build_joined(plan_join([a, b]))
    labels = ncx_labels(book)
    assert labels.count("Chapter 4: Part 4") == 1 and "Chapter 8: Part 8" in labels
    assert labels.count("Cover") == 1  # part 2's own 'Cover' entry became its titled entry
    assert labels.index("Long Road 2") == labels.index("Chapter 6: Part 6") - 1
    ncx = book.get_doc("OEBPS/toc.ncx").tree.getroot()
    orders = [int(p.get("playOrder")) for p in ncx.iter("{*}navPoint")]
    assert orders == list(range(1, len(orders) + 1))
    nav_text = " ".join(book.get_doc(book.nav_href).tree.getroot().itertext())
    assert "Long Road 2" in nav_text and "Chapter 8: Part 8" in nav_text and "Chapter 4: Part 4" in nav_text
    book.refresh_package()
    assert missing_targets(book) == {}


def test_contents_from_an_epub2_part_reach_the_nav_page(tmp_path):
    a = make_part_epub(tmp_path / "a.epub", 1, 3)
    b = make_part_epub(tmp_path / "b.epub", 4, 6, epub=2, title="Long Road 2")
    book = build_joined(plan_join([a, b]))
    nav_text = " ".join(book.get_doc(book.nav_href).tree.getroot().itertext())
    assert "Long Road 2" in nav_text and "Chapter 6: Part 6" in nav_text
    assert "Chapter 6: Part 6" in ncx_labels(book)
    assert missing_targets(book) == {}


# Identity, fonts and metadata

UUID_A = "urn:uuid:0f8fad5b-d9cb-469f-a165-70867728950e"
UUID_B = "urn:uuid:7c9e6679-7425-40de-944b-e07fc1f90ae7"


def test_joined_book_has_its_own_stable_id(tmp_path):
    from sift.epub.metadata import read_metadata

    a = make_part_epub(tmp_path / "a.epub", 1, 3, uid=UUID_A)
    b = make_part_epub(tmp_path / "b.epub", 4, 6, uid=UUID_B)
    one, two = build_joined(plan_join([a, b])), build_joined(plan_join([a, b]))
    uid = read_metadata(one).identifier
    assert uid == read_metadata(two).identifier and uid not in (UUID_A, UUID_B)
    ncx = one.get_doc("OEBPS/toc.ncx").tree.getroot()
    assert [m.get("content") for m in ncx.iter("{*}meta") if m.get("name") == "dtb:uid"] == [uid]


def test_title_and_series_after_joining_volumes(tmp_path):
    from sift.epub.metadata import read_metadata

    a = make_part_epub(tmp_path / "a.epub", 1, 5, title="Long Road Vol. 1", series="Long Road", series_index="1")
    b = make_part_epub(tmp_path / "b.epub", 6, 9, title="Long Road Vol. 2", series="Long Road", series_index="2")
    meta = read_metadata(build_joined(plan_join([a, b])))
    assert (meta.title, meta.series, meta.series_index) == ("Long Road", "", "")
    assert read_metadata(build_joined(plan_join([a, b]), title="My Omnibus")).title == "My Omnibus"


def _with_font(path, uid):
    import zipfile

    from sift.epub.book import EpubBook
    from sift.epub.obfuscation import IDPF, LENGTH, _xor, font_keys

    plain = bytes(range(256)) * 10  # stands in for a font file
    key = font_keys(EpubBook(path))[IDPF]
    enc = (
        '<encryption xmlns="urn:oasis:names:tc:opendocument:xmlns:container" '
        'xmlns:enc="http://www.w3.org/2001/04/xmlenc#"><enc:EncryptedData>'
        f'<enc:EncryptionMethod Algorithm="{IDPF}"/><enc:CipherData>'
        '<enc:CipherReference URI="OEBPS/Fonts/f.otf"/></enc:CipherData></enc:EncryptedData></encryption>'
    )
    with zipfile.ZipFile(path, "a") as zf:
        zf.writestr("META-INF/encryption.xml", enc)
        zf.writestr("OEBPS/Fonts/f.otf", _xor(plain, key, LENGTH[IDPF]))
    return plain


def test_obfuscated_fonts_from_every_part_still_decode(tmp_path):
    from sift.epub.obfuscation import IDPF, LENGTH, _xor, font_keys, obfuscated_fonts

    a = make_part_epub(tmp_path / "a.epub", 1, 3, uid=UUID_A)
    b = make_part_epub(tmp_path / "b.epub", 4, 6, uid=UUID_B)
    plain = _with_font(a, UUID_A)
    _with_font(b, UUID_B)
    book = build_joined(plan_join([a, b]))
    key = font_keys(book)[IDPF]
    assert set(obfuscated_fonts(book)) == {"OEBPS/Fonts/f.otf", "OEBPS/part2/OEBPS/Fonts/f.otf"}
    for name in obfuscated_fonts(book):
        assert _xor(book.data[name], key, LENGTH[IDPF]) == plain, name


def test_split_volumes_join_back_to_the_original_chapters(tmp_path):
    from samples import make_chapters_epub
    from sift.epub.book import EpubBook
    from sift.epub.metadata import read_metadata
    from sift.epub.split import DEFAULT_PATTERN, plan_volumes, read_contents, write_volumes

    book = EpubBook(make_chapters_epub(tmp_path / "long.epub", n=12))
    contents = read_contents(book)
    vols, _ = plan_volumes("every 5", contents)
    outs = [tmp_path / f"v{v.n}.epub" for v in vols]
    write_volumes(book, contents, vols, DEFAULT_PATTERN, outs)
    joined = build_joined(plan_join(outs))
    assert [c.label for c in read_contents(joined).chapters] == [c.label for c in contents.chapters]
    assert read_metadata(joined).title == "Long Road"
    assert missing_targets(joined) == {}


def test_chapters_nested_under_a_left_out_page_are_listed_once(tmp_path):
    """Lord of the Mysteries volumes nest every chapter under the info page: EPUBCheck saw each first chapter twice."""
    from collections import Counter

    from sift.epub.split import read_contents

    a = make_part_epub(tmp_path / "a.epub", 1, 3, nested=True)
    b = make_part_epub(tmp_path / "b.epub", 4, 6, nested=True)
    book = build_joined(plan_join([a, b]))
    ncx = book.get_doc("OEBPS/toc.ncx").tree.getroot()
    targets = Counter(p.find("{*}content").get("src") for p in ncx.iter("{*}navPoint"))
    assert [t for t, n in targets.items() if n > 1] == []
    assert "Chapter 4: Part 4" in ncx_labels(book)
    nav = book.get_doc(book.nav_href).tree.getroot()
    hrefs = Counter(a.get("href") for a in nav.iter("{*}a"))
    assert [h for h, n in hrefs.items() if n > 1] == []
    assert [c.number for c in read_contents(book).chapters] == [1, 2, 3, 4, 5, 6]


# Found in review


def test_joining_a_joined_book_with_a_new_part_keeps_every_part(tmp_path):
    from collections import Counter

    from sift.epub.writer import write_epub

    a = make_part_epub(tmp_path / "a.epub", 1, 3, css="p{color:red}")
    b = make_part_epub(tmp_path / "b.epub", 4, 6, css="p{color:blue}")
    c = make_part_epub(tmp_path / "c.epub", 7, 9, css="p{color:green}")
    ab = tmp_path / "ab.epub"
    write_epub(build_joined(plan_join([a, b])), ab)
    book = build_joined(plan_join([ab, c]))
    ids = Counter(e.get("id") for e in book.opf_doc().tree.getroot().iter("{*}item"))
    assert [i for i, n in ids.items() if n > 1] == []
    styles = {book.data[n] for n in book.data if n.endswith("s.css")}
    assert styles == {b"p{color:red}", b"p{color:blue}", b"p{color:green}"}
    assert missing_targets(book) == {}
    assert len([h for h in book.spine if h.endswith("cover.xhtml")]) == 3


def test_a_part_that_only_repeats_adds_nothing(tmp_path):
    a = make_part_epub(tmp_path / "a.epub", 1, 5)
    b = make_part_epub(tmp_path / "b.epub", 3, 5, title="Other")
    plan = plan_join([a, b])
    assert any("nothing new" in w for w in plan.warnings)
    book = build_joined(plan)
    assert not any("part2" in h for h in book.spine)
    assert "Other" not in ncx_labels(book)


def test_nav_headings_without_a_link_keep_their_chapters(tmp_path):
    import zipfile

    src = make_part_epub(tmp_path / "src.epub", 4, 6)
    b = tmp_path / "b.epub"
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(b, "w") as zout:
        for info in zin.infolist():
            if info.filename.endswith("toc.ncx"):
                continue  # a nav-only EPUB 3 part
            data = zin.read(info)
            if info.filename.endswith("nav.xhtml"):
                data = data.replace(
                    b'<nav epub:type="toc"><ol>', b'<nav epub:type="toc"><ol><li><span>Volume 2</span><ol>'
                )
                data = data.replace(b"</ol></nav>", b"</ol></li></ol></nav>")
            if info.filename.endswith("content.opf"):
                data = data.replace(b'<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>', b"")
                data = data.replace(b' toc="ncx"', b"")
            zout.writestr(info, data)
    book = build_joined(plan_join([make_part_epub(tmp_path / "a.epub", 1, 3), b]))
    assert "Chapter 5: Part 5" in ncx_labels(book)


def test_a_made_cover_page_links_an_image_name_with_a_space(tmp_path):
    import zipfile

    src = make_part_epub(tmp_path / "src.epub", 4, 6, cover_page=False)
    b = tmp_path / "b.epub"
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(b, "w") as zout:
        for info in zin.infolist():
            data = zin.read(info).replace(b"Images/cover.jpg", b"Images/my%20cover.jpg")
            info.filename = info.filename.replace("cover.jpg", "my cover.jpg")
            zout.writestr(info, data)
    book = build_joined(plan_join([make_part_epub(tmp_path / "a.epub", 1, 3), b]))
    page = next(h for h in book.spine if "part2" in h and "cover" in h)
    assert b"my%20cover.jpg" in book.data[page]


def test_a_broken_contents_file_is_a_join_error(tmp_path):
    """Callers report JoinError; a raw XMLSyntaxError ended sift join in a traceback."""
    import zipfile

    src = make_part_epub(tmp_path / "src.epub", 1, 3)
    a = tmp_path / "a.epub"
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(a, "w") as zout:
        for info in zin.infolist():
            broken = info.filename.endswith("toc.ncx")
            zout.writestr(info, b"<ncx><navMap><broken" if broken else zin.read(info))
    b = make_part_epub(tmp_path / "b.epub", 4, 6)
    with pytest.raises(JoinError):
        build_joined(plan_join([a, b]))
