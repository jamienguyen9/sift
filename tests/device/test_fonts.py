"""Fonts for the Kobo: reading families, picking styles, the Kobo fix, and the device folder."""

from __future__ import annotations

import io
import zipfile

import pytest
from fontTools.ttLib import TTFont

from font_samples import make_family, make_font
from sift import cli
from sift.device import fonts
from sift.device.fonts import (
    FontFamily,
    add_kern_table,
    device_fonts,
    install,
    kobo_family_name,
    prepare,
    read_fonts,
    remove,
)
from sift.device.kobo import KOBO_ENV, Kobo


def open_font(data: bytes) -> TTFont:
    return TTFont(io.BytesIO(data))


def kern_pairs(font: TTFont) -> dict[tuple[str, str], int]:
    return dict(font["kern"].kernTables[0].kernTable)


@pytest.fixture()
def kobo(tmp_path, monkeypatch):
    root = tmp_path / "KOBOeReader"
    (root / ".kobo").mkdir(parents=True)
    monkeypatch.setenv(KOBO_ENV, str(root))
    return Kobo(root, root.name)


def test_read_family_from_files_zip_and_woff(tmp_path):
    make_family(tmp_path / "plain")
    with zipfile.ZipFile(tmp_path / "Download.zip", "w") as zf:
        zf.writestr("static/Other-Regular.ttf", make_font("Other Sans"))
        zf.writestr("__MACOSX/static/._Other-Regular.ttf", b"junk")  # macOS clutter is ignored
        zf.writestr("OFL.txt", "licence")
    (tmp_path / "Web.woff").write_bytes(make_font("Web Font", flavor="woff"))
    (tmp_path / "broken.ttf").write_bytes(b"not a font")
    (tmp_path / "bad.zip").write_bytes(b"not a zip")
    (tmp_path / "pack.ttc").write_bytes(b"x")
    families, problems = read_fonts([tmp_path])
    assert [f.name for f in families] == ["Other Sans", "Test Serif", "Web Font"]
    test = families[1]
    assert set(test.pick()) == {"Regular", "Italic", "Bold", "BoldItalic"}
    assert test.kerning == "GPOS" and any("kern table" in n for n in test.notes())
    assert families[2].faces[0].data[:4] in (b"\x00\x01\x00\x00", b"true")  # woff unpacked to a plain font
    assert any("broken.ttf: not a font" in p for p in problems)
    assert any("bad.zip: not a valid zip" in p for p in problems)
    assert any("collections aren't supported" in p for p in problems)


def test_picks_400_and_700_from_many_weights(tmp_path):
    for style, weight in (("Light", 300), ("Regular", 400), ("Medium", 500), ("Bold", 700), ("Black", 900)):
        (tmp_path / f"Many-{style}.ttf").write_bytes(make_font("Many", style, weight))
    family = read_fonts([tmp_path])[0][0]
    picked = family.pick()
    assert (picked["Regular"].weight, picked["Bold"].weight) == (400, 700)
    assert "Italic" not in picked and "no Italic, BoldItalic" in family.notes()[0]


def test_never_uses_regular_as_bold(tmp_path):
    (tmp_path / "Only-Regular.ttf").write_bytes(make_font("Only"))
    assert list(read_fonts([tmp_path])[0][0].pick()) == ["Regular"]


def test_kobo_fix_names_and_kerning(tmp_path):
    make_family(tmp_path, family="Source Serif 4")
    family = read_fonts([tmp_path])[0][0]
    assert any("number in the name" in n for n in family.notes())
    prepared = prepare(family, kobo_fix=True)
    assert prepared.name == "KF Source Serif Four"  # no digits: the Kobo hides fonts with numbers
    assert sorted(prepared.files) == [
        "KFSourceSerifFour-Bold.ttf",
        "KFSourceSerifFour-BoldItalic.ttf",
        "KFSourceSerifFour-Italic.ttf",
        "KFSourceSerifFour-Regular.ttf",
    ]
    bold = open_font(prepared.files["KFSourceSerifFour-Bold.ttf"])
    names = bold["name"]
    assert (names.getDebugName(1), names.getDebugName(2), names.getDebugName(6)) == (
        "KF Source Serif Four",
        "Bold",
        "KFSourceSerifFour-Bold",
    )
    assert bold["OS/2"].usWeightClass == 700 and bold["head"].macStyle == 1
    assert kern_pairs(bold) == {("A", "V"): -80, ("Agrave", "V"): -200, ("T", "o"): -50}
    assert "added a kern table (3 pairs)" in prepared.notes[0]


def test_without_fix_files_are_copied_unchanged(tmp_path):
    files = make_family(tmp_path)
    prepared = prepare(read_fonts([tmp_path])[0][0], kobo_fix=False)
    assert prepared.name == "Test Serif"
    assert prepared.files["TestSerif-Regular.ttf"] == files[0].read_bytes()


def test_cff_fonts_keep_otf_and_get_renamed(tmp_path):
    make_family(tmp_path, cff=True)
    prepared = prepare(read_fonts([tmp_path])[0][0])
    font = open_font(prepared.files["KFTestSerif-Italic.otf"])
    assert font["CFF "].cff.fontNames == ["KFTestSerif-Italic"] and "kern" in font


def test_variable_font_becomes_four_static_files(tmp_path):
    (tmp_path / "Var[wght].ttf").write_bytes(make_font("Var Serif", variable=True))
    (tmp_path / "Var-Italic[wght].ttf").write_bytes(make_font("Var Serif", "Italic", italic=True, variable=True))
    family = read_fonts([tmp_path])[0][0]
    assert any("variable font" in n for n in family.notes())
    prepared = prepare(family)
    assert len(prepared.files) == 4
    for name, data in prepared.files.items():
        font = open_font(data)
        assert "fvar" not in font and "gvar" not in font
        assert font["OS/2"].usWeightClass == (700 if "Bold" in name else 400)
        assert font["name"].getDebugName(1) == "KF Var Serif"


def test_kern_cap_keeps_plain_text_pairs_first(monkeypatch):
    monkeypatch.setattr(fonts, "MAX_KERN_PAIRS", 2)
    font = open_font(make_font())
    assert add_kern_table(font) == 2
    assert kern_pairs(font) == {("A", "V"): -80, ("T", "o"): -50}  # Agrave V (-200) is stronger but rarer
    assert add_kern_table(font) == 0  # already has one: left alone


def test_family_names():
    assert kobo_family_name("Literata", True) == "KF Literata"
    assert kobo_family_name("Fira Sans 2", True) == "KF Fira Sans Two"
    assert kobo_family_name("Fira Sans 2", False) == "Fira Sans 2"


def test_install_replace_and_remove(tmp_path, kobo):
    make_family(tmp_path / "src")
    family = read_fonts([tmp_path / "src"])[0][0]
    (kobo.root / "fonts").mkdir()
    old = kobo.root / "fonts" / "KF_TestSerif_Old.ttf"  # an older install with other file names
    old.write_bytes(prepare(family).files["KFTestSerif-Regular.ttf"])
    written, replaced = install(kobo, prepare(family))
    assert replaced and not old.exists() and len(written) == 4
    assert not [p for p in (kobo.root / "fonts").iterdir() if p.name.endswith(".part")]
    on_device = device_fonts(kobo)
    assert [(d.name, len(d.files)) for d in on_device] == [("KF Test Serif", 4)]
    assert remove(on_device[0]) == 4 and device_fonts(kobo) == []


def test_cli_fonts(tmp_path, kobo, monkeypatch, capsys):
    make_family(tmp_path / "src")
    assert cli.main(["--fonts", str(tmp_path / "src")]) == 0
    assert "Test Serif: Regular, Italic, Bold, BoldItalic; kerning: GPOS" in capsys.readouterr().out
    assert cli.main(["--fonts", str(tmp_path / "src"), "--out", str(tmp_path / "out")]) == 0
    assert len(list((tmp_path / "out").glob("KFTestSerif-*.ttf"))) == 4
    monkeypatch.setattr(cli, "eject", lambda k: (True, "ejected"))
    assert cli.main(["--fonts", str(tmp_path / "src"), "--to-kobo", "--no-kobo-fix"]) == 0
    assert sorted(p.name for p in (kobo.root / "fonts").iterdir())[0] == "TestSerif-Bold.ttf"
    assert cli.main(["--kobo-fonts"]) == 0
    assert "Test Serif: TestSerif-Bold.ttf" in capsys.readouterr().out
    assert cli.main(["--fonts", str(tmp_path / "nothing-here")]) == 1


def test_family_with_no_usable_style():
    with pytest.raises(fonts.FontError, match="no Regular"):
        prepare(FontFamily("Empty", []))


async def test_fonts_screen_install_and_remove(tmp_path, kobo, monkeypatch):
    from textual.widgets import Checkbox, DataTable, Input

    from sift.files.settings import load_defaults
    from sift.tui import fonts as fonts_ui
    from sift.tui.fonts import ConfirmScreen, FontsScreen
    from sift.tui.library import LibraryApp
    from sift.tui.paths import PathScreen

    make_family(tmp_path / "MyFonts")
    (tmp_path / "Books").mkdir()
    ejected = []
    monkeypatch.setattr(fonts_ui, "eject", lambda k: ejected.append(k) or (True, "ejected"))
    app = LibraryApp(tmp_path / "Books")
    async with app.run_test(size=(140, 40)) as pilot:
        await pilot.pause()
        await pilot.press("f")
        await pilot.pause()
        assert isinstance(app.screen, PathScreen)  # no fonts folder yet: asks for one
        app.screen.query_one(Input).value = str(tmp_path / "MyFonts")
        await pilot.press("enter")
        await pilot.pause()
        screen = app.screen
        assert isinstance(screen, FontsScreen)
        local = screen.query_one("#local", DataTable)
        assert [str(c) for c in local.get_row_at(0)[:3]] == ["Test Serif", "R I B BI", "GPOS"]
        screen.query_one("#eject", Checkbox).value = True
        await pilot.press("i")
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert sorted(p.name for p in (kobo.root / "fonts").iterdir())[0] == "KFTestSerif-Bold.ttf"
        assert local.get_row_at(0)[3] == "yes" and len(ejected) == 1
        device = screen.query_one("#device", DataTable)
        assert [str(c) for c in device.get_row_at(0)[:2]] == ["KF Test Serif", "4"]
        await pilot.press("d")
        await pilot.pause()
        assert isinstance(app.screen, ConfirmScreen)
        await pilot.click("#yes")
        await pilot.pause()
        assert not list((kobo.root / "fonts").iterdir()) and device.row_count == 0
        await pilot.press("escape")
        await pilot.pause()
        assert not isinstance(app.screen, FontsScreen)
    d = load_defaults()
    assert d.fonts_folder == str((tmp_path / "MyFonts").resolve()) and d.eject is True


def test_a_font_name_cannot_point_outside_the_fonts_folder(tmp_path):
    folder = tmp_path / "in"
    folder.mkdir()
    for k, (style, weight, italic) in enumerate((("Regular", 400, False), ("Bold", 700, False))):
        (folder / f"f{k}.ttf").write_bytes(make_font("../../Evil", style, weight, italic))
    (family,) = read_fonts([folder])[0]
    for fix in (True, False):
        names = list(prepare(family, kobo_fix=fix).files)
        assert names and all("/" not in n and "\\" not in n and not n.startswith(".") for n in names), names
