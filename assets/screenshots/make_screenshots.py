"""Regenerate the README screenshots: uv run python assets/screenshots/make_screenshots.py

Builds a made-up library in a temp folder (HOME, config, cache and Kobo all point there too).
"""

from __future__ import annotations

import asyncio
import os
import random
import shutil
import sys
import tempfile
import time
import zipfile
import zlib
from pathlib import Path

OUT = Path(__file__).resolve().parent
TMP = Path(tempfile.mkdtemp(prefix="sift-shots-"))
for var, sub in (("HOME", "home"), ("XDG_CONFIG_HOME", "config"), ("XDG_CACHE_HOME", "cache"), ("SIFT_KOBO", "kobo")):
    (TMP / sub).mkdir()
    os.environ[var] = str(TMP / sub)
LIBRARY = TMP / "home" / "Books"
SIZE = (120, 30)

HEAD = (
    '<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE html>\n'
    '<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="en" lang="en"><head><title>{title}</title></head><body>\n'
)
CONTAINER = """<?xml version="1.0"?><container version="1.0"
xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>
<rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>"""

# A scraped web novel: watermarks (one with a Cyrillic a), typos, stray spacing, a translator's note.
MESSY = [
    (
        "Chapter 1: The Lantern Road",
        """<p>The caravan left Velmora before dawn , and Ilsa walked beside the the lead wagon.</p>
<p>"Keep your lantern low," said Old Tamsin. lanternnovels.xyz "The marsh lights follow anything that shines."</p>
<p>Ilsa had not slept... she could still hear the bells from the city walls.</p>
<p>She would recieve her first wages at the river crossing, if the wagons got that far.</p>
<p>The road narrowed between the reeds.Somewhere ahead, a heron called twice.</p>""",
    ),
    (
        "Chapter 2: Marsh Lights",
        """<p>By noon the fog had thickened into something almost solid ( T/N: the original word means "milk-fog" ).</p>
<p>"Don't look at them," Tamsin warned, but Ilsa was already looking. lanternnovels.xyz</p>
<p>Three pale lights hung over the water,  waiting.</p>
<p>She definately heard her name, spoken in her mother's voice.</p>
<p>The lights drifted closer -- then, all at once, they went out.</p>""",
    ),
    (
        "Chapter 3: The Ferryman",
        """<p>The ferryman's hut stood l\u0430nternnovels.xyz on stilts above the black water.</p>
<p>"Two coins for the crossing," he said. "Three if the girl keeps that lantern."</p>
<p>Ilsa held it tighter. It was was the only thing she had brought from home.</p>
<p>Tamsin paid four, and said nothing at all .</p>
<p>Tamsin did not look back.</p>""",
    ),
]

CLEAN = [("Chapter 1", "<p>It was a bright cold day in spring, and the orchard was in bloom.</p>")]

# Title, authors, series, number, size in MB, days since it changed; KEPUB and cleaned (in old/) where noted.
BOOKS = [
    ("The Lantern Road", ["Mara Ellison"], "Marsh Lights", "1", 1.4, 0, MESSY),
    ("The Ferryman's Daughter", ["Mara Ellison"], "Marsh Lights", "2", 1.6, 3, CLEAN),
    ("A Quiet Orchard", ["Theo Vance"], "", "", 0.4, 40, CLEAN),
    ("Salt and Starlight", ["Priya Okafor"], "", "", 0.9, 12, CLEAN),
    ("The Clockmaker's Garden", ["Theo Vance"], "", "", 0.6, 95, CLEAN),
    ("Northbound", ["Elin Sato"], "The Long Winter", "1", 2.3, 21, CLEAN),
    ("Southbound", ["Elin Sato"], "The Long Winter", "2", 2.1, 20, CLEAN),
    ("Paper Moons", ["Jonah Reyes"], "", "", 0.3, 160, CLEAN),
    ("Ten Thousand Doors of Rain", ["Ana Whitlock"], "", "", 4.8, 7, CLEAN),
    ("The Glass Cartographer", ["Rafe Okonkwo"], "Atlas of Ash", "1", 1.1, 64, CLEAN),
    ("A Map of Small Fires", ["Rafe Okonkwo"], "Atlas of Ash", "2", 1.2, 63, CLEAN),
    ("What the River Keeps", ["Sela Marsh"], "", "", 0.7, 230, CLEAN),
]
KEPUB = {"Northbound", "Southbound"}
CLEANED = {"Northbound", "Southbound", "A Quiet Orchard"}


def make_book(path: Path, title: str, authors: list[str], series: str, index: str, mb: float, chapters) -> None:
    creators = "".join(f"<dc:creator>{a}</dc:creator>" for a in authors)
    series_meta = (
        f'<meta name="calibre:series" content="{series}"/><meta name="calibre:series_index" content="{index}"/>'
        if series
        else ""
    )
    items = "".join(
        f'<item id="c{k}" href="Text/ch{k}.xhtml" media-type="application/xhtml+xml"/>' for k in range(len(chapters))
    )
    spine = "".join(f'<itemref idref="c{k}"/>' for k in range(len(chapters)))
    nav_items = "".join(f'<li><a href="Text/ch{k}.xhtml">{t}</a></li>' for k, (t, _) in enumerate(chapters))
    opf = f"""<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="uid">
<metadata xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:opf="http://www.idpf.org/2007/opf">
<dc:identifier id="uid">urn:uuid:{zlib.crc32(title.encode()):032x}</dc:identifier><dc:title>{title}</dc:title>{creators}
<dc:language>en</dc:language><dc:publisher>Fernhill Press</dc:publisher><dc:date>2025-06-14</dc:date>
<dc:subject>Fantasy</dc:subject><dc:subject>Web novel</dc:subject>
<dc:description>A caravan crosses the marsh before winter, and Ilsa carries the only lantern.</dc:description>
{series_meta}<meta property="dcterms:modified">2026-01-01T00:00:00Z</meta></metadata>
<manifest><item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>{items}
<item id="map" href="Images/map.jpg" media-type="image/jpeg"/></manifest>
<spine>{spine}</spine></package>"""
    nav = (
        HEAD.format(title="Contents").replace("<html ", '<html xmlns:epub="http://www.idpf.org/2007/ops" ')
        + f'<nav epub:type="toc"><ol>{nav_items}</ol></nav></body></html>'
    )
    with zipfile.ZipFile(path, "w") as zf:
        info = zipfile.ZipInfo("mimetype")
        zf.writestr(info, "application/epub+zip")
        zf.writestr("META-INF/container.xml", CONTAINER, zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/content.opf", opf, zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/nav.xhtml", nav, zipfile.ZIP_DEFLATED)
        for k, (heading, body) in enumerate(chapters):
            page = HEAD.format(title=heading) + f"<h1>{heading}</h1>\n{body}\n</body></html>"
            zf.writestr(f"OEBPS/Text/ch{k}.xhtml", page, zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/Images/map.jpg", random.Random(title).randbytes(int(mb * 1_000_000)))  # for a real size


def build_library() -> None:
    (LIBRARY / "old").mkdir(parents=True)
    now = time.time()
    for title, authors, series, index, mb, days, chapters in BOOKS:
        path = LIBRARY / (f"{title}.kepub.epub" if title in KEPUB else f"{title}.epub")
        make_book(path, title, authors, series, index, mb, chapters)
        when = now - days * 86400 - 3600
        os.utime(path, (when, when))
        if title in CLEANED:
            shutil.copy(path, LIBRARY / "old" / f"{title}.epub")


async def settle(pilot) -> None:
    """Wait for background jobs (the scan) and let the screen redraw."""
    from sift.tui.progress import WorkScreen

    while True:
        await pilot.app.workers.wait_for_complete()
        await pilot.pause()
        if not isinstance(pilot.app.screen, WorkScreen):
            await pilot.pause(0.3)
            return


def shoot(app, name: str) -> None:
    app.save_screenshot(filename=f"{name}.svg", path=str(OUT))
    print(f"wrote {OUT / name}.svg")


async def main() -> None:
    from sift.tui.library import BookTable, LibraryApp

    app = LibraryApp(LIBRARY)
    async with app.run_test(size=SIZE) as pilot:
        await settle(pilot)
        table = app.query_one(BookTable)
        lantern = next(i for i in range(table.row_count) if "Lantern" in str(table.get_row_at(i)[1]))
        table.move_cursor(row=lantern)
        await pilot.pause(0.3)
        shoot(app, "library")

        await pilot.press("m")
        await settle(pilot)
        shoot(app, "metadata")
        await pilot.press("escape")
        await settle(pilot)

        table.focus()
        table.move_cursor(row=lantern)
        await pilot.press("enter")
        await settle(pilot)
        await pilot.press("down", "enter", "down", "down")  # open the watermark group, highlight a place
        await pilot.pause(0.3)
        shoot(app, "review")

        await pilot.press("ctrl+a")
        await settle(pilot)
        shoot(app, "apply")


if __name__ == "__main__":
    build_library()
    if "--build-only" in sys.argv:  # leave the library there to try by hand
        print(LIBRARY)
        sys.exit()
    try:
        asyncio.run(main())
    finally:
        shutil.rmtree(TMP)
