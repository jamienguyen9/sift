"""Small sample books used by the tests. Each one packs many tricky cases into one chapter."""

from __future__ import annotations

import re
import zipfile
from pathlib import Path

HEAD = (
    '<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE html>\n'
    '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" '
    'xml:lang="en" lang="en"><head><title>t</title></head><body>\n'
)


TAIL = "\n</body></html>"


CH1 = (
    HEAD
    + """
<h1>Chapter XIV</h1>
<p> Hermione walked into the the room. Hermione’s wand glowed.</p>
<p>Everyone looked at Hermione, and then at Fenwick. Mr. Fenwick sighed.</p>
<p>Zarquon smiled at nobody in particular.</p>
<p>He said she would recieve it, and she did recieve it.</p>
<p><em>Bonjour</em>, said Pierre. <i>Sacré bleu</i>, he muttered. <span xml:lang="de">Gemütlichkeit</span> was missing.</p>
<p>I was just lookin’ around, nothin’ doin’. Hmmmm. Shhh. Nooooo! See part iv for more.</p>
<p>The café was naïve and beau\u00adtiful.</p>
<p>The glorbix hummed. A glorbix sang. Two glorbix danced. The glorbix slept. One glorbix woke. Old glorbix.</p>
<p>They flew to Bora Bora. She had had enough. Go go go! It was very very cold.</p>
<p>First- and second-class tickets. I- I don’t know. He was go- going home. It was in- side the box.</p>
<p>Later that day Ashworth arrived. Then Ash- worth left again.</p>
<p>“Wait\u2014" she said. He is 5'10" tall. 'Tis the season, ’tis true.</p>
<p>She paused... then. Chicago style . . . . And spaced . . . here.</p>
<p>Pages 2--3 were torn--badly.</p>
<p>-- -- --</p>
<p>Visit www.Example.Com today. It ended.Then it began.</p>
<p>It was over.  Next day came.</p>
<p>Line one,<br/> line two</p>
<p>come<br/>come away</p>
<p id="anchor1"></p>
<p></p>
<p class="calibre2">\u00a0</p>
<div class="poem"><p class="line">\u00a0\u00a0Indented verse line</p></div>
<p>He said <em>hello</em> .</p>
<p>She walked down the long and winding road toward the village and</p>
<p id="cont">then she stopped to rest.</p>
<p>It was ﬁnally done.</p>
<p>The <em>the</em> emphasis.</p>
<p>“Curly” ‘quotes’ “dominate” “this” ‘book’ “so” “straight” “ones” “get” “fixed”.</p>
"""
    + TAIL
)


CH2_BROKEN = HEAD + "<p>Unclosed <em>tag</p>" + TAIL


OPF = """<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id">
<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:identifier id="id">x</dc:identifier>
<dc:title>T</dc:title><dc:language>en</dc:language></metadata>
<manifest><item id="c1" href="Text/ch1.xhtml" media-type="application/xhtml+xml"/>
<item id="c2" href="Text/ch2.xhtml" media-type="application/xhtml+xml"/>
<item id="css" href="Styles/s.css" media-type="text/css"/></manifest>
<spine><itemref idref="c1"/><itemref idref="c2"/></spine></package>"""


CONTAINER = """<?xml version="1.0"?><container version="1.0"
xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>
<rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>"""


def make_epub(path: Path, ch1: str = CH1, extra: dict[str, bytes] | None = None) -> Path:
    with zipfile.ZipFile(path, "w") as zf:
        zi = zipfile.ZipInfo("mimetype")
        zi.compress_type = zipfile.ZIP_STORED
        zf.writestr(zi, "application/epub+zip")
        zf.writestr("META-INF/container.xml", CONTAINER, zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/content.opf", OPF, zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/Text/ch1.xhtml", ch1.encode(), zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/Text/ch2.xhtml", CH2_BROKEN.encode(), zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/Styles/s.css", "p{text-indent:1em}", zipfile.ZIP_DEFLATED)
        for k, v in (extra or {}).items():
            zf.writestr(k, v, zipfile.ZIP_DEFLATED)
    return path


def found(issues, checker, original=None, key=None):
    return [
        i
        for i in issues
        if i.checker.id == checker
        and (original is None or i.original == original)
        and (key is None or key in i.f.group)
    ]


def para_with(issues_or_book, needle):
    book = issues_or_book
    return next(p for p in book.paragraphs() if needle in p.text)


# From a real scraped novel (Shadow Slave): disguised watermarks, lookalike letters,
# OCR l/I swaps, 'en_US' tags, name typos, mojibake.
NAME_FILL = " ".join(["Nephis nodded."] * 25 + ["The Saint stood."] * 25)


WEB = (
    HEAD.replace('xml:lang="en" lang="en"', 'xml:lang="en_US"')
    + f"""
<h1>Chapter 333: ln the Belly of the Beast</h1>
<p>{NAME_FILL}</p>
<p>Sunny felt his feet leaving the ground. lіghtnоvеlcave․c~оm. His voice was full of indignation.</p>
<p>She was surrounded by notebooks and writing implements. lіghtnоvеlcаvе.c\u034fo\u034fm.</p>
<p>It allows a mental link. \U0001d5c5\U0001d5c2\U0001d5c0\U0001d5c1\U0001d5cd\U0001d5c7\U0001d5c8\U0001d5cf\U0001d5be\U0001d5c5\U0001d5bc\U0001d5ba\U0001d5cf\U0001d5be․\U0001d5bc\U0001d5c8\U0001d5c6. Don't worry.</p>
<p>ᰍaꪧda ᱅o᱇ꫪl The Stone Saint held the rear.</p>
<p>She once wrote a web novel about light novel readers.</p>
<p>As Sunny's сheeks turned red, his stroтger stomach growled.</p>
<p>"Damnation.â\u0080\u0099 he said.</p>
<p>One more suited to your technique. "</p>
<p>The lsland was quiet. lt rolled on.</p>
<p>Later that day npehis smiled, and the Sait bowed to everyone present.</p>
<p>The glorp ate. A glorp slept. Old glorp. Many glorps swam.</p>
<p>His bloodred eyes. He leamed the truth. "Wha\u2014 what?" He fought him- drowning in foes.</p>
"""
    + TAIL
)


NCX = """<?xml version="1.0" encoding="utf-8"?><ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1"
xml:lang="en_US"><head><meta name="dtb:uid" content="x"/></head><docTitle><text>T</text></docTitle><navMap>
<navPoint id="n1" playOrder="1"><navLabel><text>1013: Т\ufeffh\ufeffе Fаll</text></navLabel>
<content src="Text/ch1.xhtml"/></navPoint></navMap></ncx>"""


def make_web_epub(path: Path) -> Path:
    opf = (
        OPF.replace("<dc:language>en</dc:language>", "<dc:language>en_US</dc:language>")
        .replace(
            '<item id="c2" href="Text/ch2.xhtml" media-type="application/xhtml+xml"/>',
            '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>',
        )
        .replace('<itemref idref="c2"/>', "")
        .replace("<spine>", '<spine toc="ncx">')
    )
    with zipfile.ZipFile(path, "w") as zf:
        zi = zipfile.ZipInfo("mimetype")
        zf.writestr(zi, "application/epub+zip")
        zf.writestr("META-INF/container.xml", CONTAINER, zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/content.opf", opf, zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/toc.ncx", NCX.encode(), zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/Text/ch1.xhtml", WEB.encode(), zipfile.ZIP_DEFLATED)
    return path


def make_toc_epub(
    path: Path,
    bodies: list[str],
    labels: list[str] | None = None,
    *,
    title: str = "T",
    author: str = "",
    series: str = "",
    series_index: str = "",
) -> Path:
    """A WebToEpub-style book: one chapter file per body, a toc.ncx labelled 'Chapter N' (or labels)."""
    labels = labels or [f"Chapter {k}" for k in range(1, len(bodies) + 1)]
    head = f"<dc:title>{title}</dc:title>" + (f"<dc:creator>{author}</dc:creator>" if author else "")
    if series:
        head += f'<meta name="calibre:series" content="{series}"/><meta name="calibre:series_index" content="{series_index}"/>'
    items = "".join(
        f'<item id="c{k}" href="Text/c{k}.xhtml" media-type="application/xhtml+xml"/>' for k in range(len(bodies))
    )
    refs = "".join(f'<itemref idref="c{k}"/>' for k in range(len(bodies)))
    opf = OPF.split("<manifest>")[0].replace("<dc:title>T</dc:title>", head) + (
        f'<manifest>{items}<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/></manifest>'
        f'<spine toc="ncx">{refs}</spine></package>'
    )
    points = "".join(
        f'<navPoint id="n{k}" playOrder="{k + 1}"><navLabel><text>{t}</text></navLabel>'
        f'<content src="Text/c{k}.xhtml"/></navPoint>'
        for k, t in enumerate(labels)
    )
    ncx = NCX.split("<navMap>")[0] + f"<navMap>{points}</navMap></ncx>"
    with zipfile.ZipFile(path, "w") as zf:
        zi = zipfile.ZipInfo("mimetype")
        zf.writestr(zi, "application/epub+zip")
        zf.writestr("META-INF/container.xml", CONTAINER, zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/content.opf", opf, zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/toc.ncx", ncx.encode(), zipfile.ZIP_DEFLATED)
        for k, body in enumerate(bodies):
            zf.writestr(f"OEBPS/Text/c{k}.xhtml", (HEAD + body + TAIL).encode(), zipfile.ZIP_DEFLATED)
    return path


# From The Academy's Undercover Professor (WebToEpub): a bare 'Chapter N' heading, the real title in bold
# on the line under it. Red herrings: a story line starting with the number, a titled heading, a wrong number.
TITLE_LINES = [
    "<h1>Chapter 1</h1><p><b>C1:</b> <b>To the Capital of the Empire (1)</b></p><p>Most parents dream.</p>",
    "<h1>Chapter 2</h1><p><strong>Chapter 2 \u2013 Side Story 1: The End (1)</strong></p><p>It began.</p>",
    "<h1>Chapter 3</h1><p>3: the count was wrong, she said.</p><p>He nodded.</p>",
    "<h1>Chapter 4: Dawn</h1><p><b>Chapter 4: Dawn again</b></p><p>Light.</p>",
    "<h1>Chapter 5</h1><p><b>C6: Wrong number</b></p><p>Rain.</p>",
    "<h1>Chapter 6</h1><p><strong>Chapter 6 Esmeralda (2</strong>)</p><p>She smiled.</p>",
    "<h1>Chapter 7</h1><p><b>Chapter 7: The Apostles (2)</b><b><br/>\n</b></p><p>A new order.</p>",
    '<h1>Chapter 8</h1><p><b>C8: The Map</b><img src="map.png" alt="map"/></p><p>North.</p>',
]


# From a real scraped novel (Reverend Insanity): zero-width fingerprints, site footers,
# translator credits, phrase watermarks, onomatopoeia, UK spelling.
ZW = "\u200c"


ZW_PARA = " ".join(f"{ZW}{w}{ZW}" for w in "At this moment, inside Heavenly Court, Fang Yuan’s plan worked.".split())


RI = (
    HEAD
    + f"""
<h1>Chapter 300</h1>
<p><strong>Translator:\u00a0</strong>ChibiGeneral\u00a0<i></i>\u00a0<strong>Editor:\u00a0</strong>ChibiGeneral</p>
<p>Translator:ChibiGeneral | Editor: ChibiGeneral Dong Fang Yu Liang lived up to his name.</p>
<p>{ZW_PARA}</p>
<p>{ZW}</p>
<p>Guh.{ZW} {ZW}</p>
<p>Fang Yuan’s eyes narrowed; he recognised the demeanour of a metre-tall foe and took no offence.</p>
<p>It was marvellous and unrecognisable. They had occured before. Those f*cking wolves! The area was 9 km².</p>
<p>The way surpassed its original limits.\u00a0 ( NovelFull )</p>
<p>( NovelFull )\u00a0 \u00a0 To think that Chu Du also came.</p>
<p>Mo Yao shouted again.\u00a0/ update by NovelFull.Com</p>
<p>Read more chapter on NovelFull</p>
<p>It poured on this parched land.Read more chapter on NovelFull</p>
<p>He left the plain.\u00a0 \u2013 You’re reading on NovelFull .Tks!</p>
<p>Fang Yuan released them.Read comics on our webnovel.live</p>
<p>He won in one move.Read more chapter at vipnovel</p>
<p>URL: https://novelfull.com/reverend-insanity.html</p>
<p>The novelist wanted to read more chapters in this novel.</p>
<p>Crack crack! The ice split. Crack crack, again. He saw the the gate.</p>
<p>Guh.</p>
<p>Guh.</p>
<p>Piak piak piak! They strategize together, hahahaha.</p>
<p>COMMENT</p>
<div align="left">
        If you find any errors ( broken links, non-standard content, etc.. ), Please let us know &lt; report chapter &gt; so we can fix it as soon as possible. </div>
"""
    + TAIL
)


XHTML11 = (
    '<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.1//EN" '
    '"http://www.w3.org/TR/xhtml11/DTD/xhtml11.dtd">\n<html xmlns="http://www.w3.org/1999/xhtml">'
    "<head><title>t</title></head><body>"
)


MARKUP_CH = (
    XHTML11
    + """<h1>Chapter 475 - Soaring Cultivation</h1>
<nav class="navbar"><div><p/><p>Chapter 475: Soaring Cultivation</p></div></nav>
<section class="container"><article class="row"><div><p>The sea surged.</p></div></article></section>
<h3><div><img src="../Images/a.jpg" alt=""/></div><i/> ChibiGeneral</h3>
<p>A move called one watery chapter<a role="doc-noteref" href="chrome-extension://abc/OEBPS/c.xhtml#n1">[1]</a>, it is famous!</p>
<p>See <a href="chrome-extension://abc/OEBPS/c.xhtml#here">this part</a> and <a href="file:///x/c.xhtml#gone">that link</a>.</p>
<p id="here">Target.</p>
<div align="left">Footer text</div>
<p><a data-report-l1="x" href="https://example.com/">COMMENT</a></p>
</body></html>"""
)


# Metadata samples: EPUB 2 (opf:role, calibre series, cover meta) and
# EPUB 3 (refines, collections, cover-image, a cover page).
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 32
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32

OPF2 = """<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="2.0" unique-identifier="uid">
<metadata xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:opf="http://www.idpf.org/2007/opf">
<dc:identifier id="uid">urn:isbn:123</dc:identifier><dc:title>Old Title</dc:title>
<dc:creator opf:role="aut" opf:file-as="Doe, Jane">Jane Doe</dc:creator>
<dc:creator opf:role="ill">Ivy Painter</dc:creator><dc:language>en</dc:language>
<dc:subject>Fantasy</dc:subject><meta name="calibre:series" content="Saga"/>
<meta name="calibre:series_index" content="2"/><meta name="cover" content="cov"/></metadata>
<manifest><item id="c1" href="Text/ch1.xhtml" media-type="application/xhtml+xml"/>
<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>
<item id="cov" href="Images/cover.jpg" media-type="image/jpeg"/></manifest>
<spine toc="ncx"><itemref idref="c1"/></spine></package>"""

OPF3 = """<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="uid">
<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:identifier id="uid">urn:uuid:1</dc:identifier>
<dc:title>Old Title</dc:title><dc:creator id="a1">Jane Doe</dc:creator>
<meta refines="#a1" property="role" scheme="marc:relators">aut</meta>
<dc:creator id="t1">Tom Translator</dc:creator><meta refines="#t1" property="role" scheme="marc:relators">trl</meta>
<dc:language>en</dc:language><meta property="belongs-to-collection" id="c">Saga</meta>
<meta refines="#c" property="collection-type">series</meta><meta refines="#c" property="group-position">2</meta>
<meta property="dcterms:modified">2000-01-01T00:00:00Z</meta></metadata>
<manifest><item id="c1" href="Text/ch1.xhtml" media-type="application/xhtml+xml"/>
<item id="cp" href="Text/cover.xhtml" media-type="application/xhtml+xml"/>
<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>
<item id="cov" href="Images/cover.jpg" media-type="image/jpeg" properties="cover-image"/></manifest>
<spine toc="ncx"><itemref idref="cp"/><itemref idref="c1"/></spine></package>"""

COVER_PAGE = HEAD + '<div><img src="../Images/cover.jpg" alt="cover"/></div>' + TAIL
META_NCX = re.sub(r"<navLabel><text>[^<]*</text>", "<navLabel><text>Chapter</text>", NCX).replace(
    "<text>T</text>", "<text>Old Title</text>"
)


def make_meta_epub(path: Path, version: int = 3, cover: bool = True) -> Path:
    """A small book for metadata tests (EPUB 2 or 3, with or without a cover image)."""
    assert cover or version == 2, "the EPUB 3 sample always has a cover page"
    opf = OPF3 if version == 3 else OPF2
    if not cover:
        opf = opf.replace('<meta name="cover" content="cov"/>', "")
        opf = opf.replace('<item id="cov" href="Images/cover.jpg" media-type="image/jpeg"/>', "")
    with zipfile.ZipFile(path, "w") as zf:
        zi = zipfile.ZipInfo("mimetype")
        zf.writestr(zi, "application/epub+zip")
        zf.writestr("META-INF/container.xml", CONTAINER, zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/content.opf", opf, zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/toc.ncx", META_NCX.encode(), zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/Text/ch1.xhtml", (HEAD + "<p>Hello there.</p>" + TAIL).encode(), zipfile.ZIP_DEFLATED)
        if version == 3:
            zf.writestr("OEBPS/Text/cover.xhtml", COVER_PAGE.encode(), zipfile.ZIP_DEFLATED)
        if cover:
            zf.writestr("OEBPS/Images/cover.jpg", JPEG, zipfile.ZIP_DEFLATED)
    return path


# Book for split tests: cover, HTML contents page, numbered chapters, a side story after
# chapter 2, an image only chapter 3 uses, a link from 5 back to 1, nav page and toc.ncx.
def _chapter_title(k: int, numbered: bool) -> str:
    return f"Chapter {k}: Part {k}" if numbered else f"The Road Goes On ({k})"


def make_chapters_epub(path: Path, n: int = 12, numbered: bool = True, nav_last: bool = False) -> Path:
    """A book with n chapters for split tests (see the comment above); nav_last puts nav.xhtml last in the spine."""
    chapters = [(f"Text/ch{k}.xhtml", _chapter_title(k, numbered)) for k in range(1, n + 1)]
    chapters.insert(2, ("Text/side.xhtml", "Side Story"))
    items = "".join(
        f'<item id="i{k}" href="{h}" media-type="application/xhtml+xml"/>' for k, (h, _) in enumerate(chapters)
    )
    spine = "".join(f'<itemref idref="i{k}"/>' for k in range(len(chapters)))
    opf = f"""<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="uid">
<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:identifier id="uid">urn:uuid:1234</dc:identifier>
<dc:identifier>urn:isbn:9780000000000</dc:identifier><dc:title>Long Road</dc:title>
<dc:creator>Jane Doe</dc:creator><dc:language>en</dc:language>
<meta property="dcterms:modified">2000-01-01T00:00:00Z</meta></metadata>
<manifest><item id="cp" href="Text/cover.xhtml" media-type="application/xhtml+xml"/>
<item id="toc" href="Text/contents.xhtml" media-type="application/xhtml+xml"/>
<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>
<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>
<item id="cov" href="Images/cover.jpg" media-type="image/jpeg" properties="cover-image"/>
<item id="img3" href="Images/map.png" media-type="image/png"/>
<item id="css" href="Styles/s.css" media-type="text/css"/>{items}</manifest>
<spine toc="ncx"><itemref idref="cp"/><itemref idref="toc"/>{spine}{'<itemref idref="nav"/>' if nav_last else ""}</spine>
<guide><reference type="text" title="Start" href="Text/ch1.xhtml"/></guide></package>"""
    links = "".join(f'<li><a href="{h.split("/")[1]}">{t}</a></li>' for h, t in chapters)
    nav_links = "".join(f'<li><a href="{h}">{t}</a></li>' for h, t in chapters)
    nav = (
        HEAD
        + f'<nav epub:type="toc"><ol><li><a href="Text/cover.xhtml">Cover</a></li>{nav_links}</ol></nav>'
        + '<nav epub:type="landmarks"><ol><li><a epub:type="bodymatter" href="Text/ch1.xhtml">Start</a></li></ol></nav>'
        + TAIL
    )
    points = "".join(
        f'<navPoint id="p{k}" playOrder="{k + 1}"><navLabel><text>{t}</text></navLabel><content src="{h}"/></navPoint>'
        for k, (h, t) in enumerate(chapters, 1)
    )
    ncx = (
        '<?xml version="1.0" encoding="utf-8"?><ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">'
        '<head><meta name="dtb:uid" content="urn:uuid:1234"/></head><docTitle><text>Long Road</text></docTitle>'
        '<navMap><navPoint id="p0" playOrder="1"><navLabel><text>Cover</text></navLabel>'
        f'<content src="Text/cover.xhtml"/></navPoint>{points}</navMap></ncx>'
    )
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr(zipfile.ZipInfo("mimetype"), "application/epub+zip")
        zf.writestr("META-INF/container.xml", CONTAINER, zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/content.opf", opf, zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/nav.xhtml", nav, zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/toc.ncx", ncx, zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/Text/cover.xhtml", COVER_PAGE, zipfile.ZIP_DEFLATED)
        zf.writestr(
            "OEBPS/Text/contents.xhtml", HEAD + f"<h1>Contents</h1><ol>{links}</ol>" + TAIL, zipfile.ZIP_DEFLATED
        )
        zf.writestr("OEBPS/Images/cover.jpg", JPEG, zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/Images/map.png", PNG, zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/Styles/s.css", "p{margin:0}", zipfile.ZIP_DEFLATED)
        for h, t in chapters:
            body = f'<h1 id="top">{t}</h1><p>Text of {t}.</p>'
            if h == "Text/ch3.xhtml":
                body += '<p><img src="../Images/map.png" alt="map"/></p>'
            if h == "Text/ch5.xhtml":
                body += '<p>As told in <a href="ch1.xhtml#top">the first chapter</a>, it rained.</p>'
            zf.writestr(f"OEBPS/{h}", HEAD + body + TAIL, zipfile.ZIP_DEFLATED)
    return path


# Scraped novel for the "Titles & chapters" checks: site name in the title, '<unknown>' author,
# mismatched contents labels, repeated titles, a scraper note, doubled separators,
# a duplicate chapter (ch4 = ch3) and a gap (no chapter 6).
PARA = "<p>" + "The wind moved through the valley and the old trees answered it softly. " * 10 + "</p>"
MESSY = [
    # (file, contents label, body)
    ("ch1.xhtml", "1: Dawn", "<h1>Chapter 1: Dawn</h1><p>Chapter 1: Dawn</p><p>It began at dawn.</p>" + PARA),
    ("ch2.xhtml", "Chapter 2 -  Rain", "<h1>Chapter 2 - Rain</h1><div><h2>Chapter 2: Rain</h2></div><p>It rained.</p>"),
    ("ch3.xhtml", "Chapter 3 - : Storm", "<h1>Chapter 3 - : Storm</h1>" + PARA.replace("wind", "storm")),
    ("ch4.xhtml", "Chapter 4 - Storm Again", "<h1>Chapter 4 - Storm Again</h1>" + PARA.replace("wind", "storm")),
    ("ch5.xhtml", "Chapter 5: - Calm [Correct title]", "<h1>Chapter 5: - Calm [Correct title]</h1><p>Calm.</p>"),
    ("ch7.xhtml", "Chapter 7 - Home", "<h1>Chapter 7 - Home</h1><p>Chapter 1: Dawn</p><p>Home at last.</p>"),
]


def make_messy_epub(path: Path) -> Path:
    """A scraped web novel full of title and chapter problems (see the comment above)."""
    items = "".join(
        f'<item id="c{k}" href="Text/{f}" media-type="application/xhtml+xml"/>' for k, (f, _, _) in enumerate(MESSY)
    )
    opf = f"""<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="uid">
<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:identifier id="uid">urn:uuid:12345678-1234-5678-1234-567812345678</dc:identifier>
<dc:title>Long Road Novel Chapters | Light Novel World</dc:title><dc:creator id="a1">&lt;unknown&gt;</dc:creator>
<meta refines="#a1" property="role" scheme="marc:relators">aut</meta><dc:language>en</dc:language>
<meta property="dcterms:modified">2000-01-01T00:00:00Z</meta></metadata>
<manifest><item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>
<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>{items}</manifest>
<spine toc="ncx">{"".join(f'<itemref idref="c{k}"/>' for k in range(len(MESSY)))}</spine></package>"""
    points = "".join(
        f'<navPoint id="p{k}" playOrder="{k}"><navLabel><text>{label}</text></navLabel><content src="Text/{f}"/></navPoint>'
        for k, (f, label, _) in enumerate(MESSY, 1)
    )
    ncx = (
        '<?xml version="1.0" encoding="utf-8"?><ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">'
        '<head><meta name="dtb:uid" content="urn:uuid:12345678-1234-5678-1234-567812345678"/></head>'
        f"<docTitle><text>Long Road Novel Chapters | Light Novel World</text></docTitle><navMap>{points}</navMap></ncx>"
    )
    nav_items = "".join(f'<li><a href="Text/{f}">{label}</a></li>' for f, label, _ in MESSY)
    nav = HEAD + f'<nav epub:type="toc"><ol>{nav_items}</ol></nav>' + TAIL
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr(zipfile.ZipInfo("mimetype"), "application/epub+zip")
        zf.writestr("META-INF/container.xml", CONTAINER, zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/content.opf", opf, zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/toc.ncx", ncx, zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/nav.xhtml", nav, zipfile.ZIP_DEFLATED)
        for f, _, body in MESSY:
            zf.writestr(f"OEBPS/Text/{f}", HEAD + body + TAIL, zipfile.ZIP_DEFLATED)
    return path


# Cases found on real books (Lord of the Mysteries, Flowers for Algernon, Standard Ebooks' Siddhartha).
MORETTI_FILL = " ".join(["Moretti nodded."] * 25)


REAL = (
    HEAD
    + f"""
<p>{MORETTI_FILL}</p>
<p>This was the apartment where the Morettis had lived.</p>
<p>The class number was 813'.54 in the catalogue.</p>
<p>"Officers! A criminal attacked me! " Klein shouted with great skill.</p>
<p>Chief Colin let out a sigh. " Let Aiflor come to me."</p>
<p>He muttered " and then fell silent.</p>
<p>There was a '1' on the coin, and the '90s were long gone.</p>
<p>It was placed on the side of Mr. Fool 's hand.</p>
<p>The sacrifices were excellent\ufeff\u2014but was that all? It was\ufeff\u2014perhaps\ufeff\u2014enough.</p>
<p>A stray mark in the mid\ufeffdle of a word.</p>
<p>She sighed.Read the next chapter on our vipnovel.com</p>
<p>Wine here was not sold, and the self- brewed ale was the only drink.</p>
<p>Wearing a small bonnet, Sharron moved her head indiscemibly to the side.</p>
<p>He met Tumer at the gate and Tumer smiled.</p>
<p>He sat down at the long table in the hall.</p>
<p>Not wanting to see the food go to waste, he ate as much as he</p>
<p>could.</p>
<p>the woods are lovely and dark and so deep</p>
<p>but I have promises to keep and far</p>
<p>miles to go.</p>
"""
    + TAIL
)


AD_PAGE = (
    HEAD
    + """
<p>Stay up to date On Light Novels by Downloading our mobile App</p>
<p>Zerobooks Android</p>
<p>Download all your Favorite Light Novels</p>
<p>Jnovels.com</p>
"""
    + TAIL
)


def scan_chapter(path: Path, ch1: str):
    """Make a book whose first chapter is ch1, scan it; returns (book, issues)."""
    from sift.clean.spell import SpellBackend
    from sift.common.config import Config
    from sift.detect.scan import scan
    from sift.epub.book import EpubBook

    book = EpubBook(make_epub(path, ch1=ch1))
    book.load("en")
    cfg = Config(lang="en")
    cfg.spell = SpellBackend.create(cfg)
    return book, scan(book, cfg)


# From The Author's POV (freewebnovel): '<p> Text\n</p>' paragraphs, watermarks in a <subtxt> tag
# disguised with odd letters, panda-novel lead-ins, ASCII arrows, 'l'm' for 'I'm'.
POV = (
    HEAD
    + """
<h1>Chapter 3 - l’m Back [2]</h1>
<h2>Chapter 3 - l'm Back [2]</h2>
<p> What made air trains so special was the fact that they levitated.\n</p>
<p> Type<subtxt> freewebnoveℓ.com</subtxt></p>
<p> He nodded.\n<subtxt> fгee\U0001d464ebɳoveɭ.cøm</subtxt></p>
<p> The guard sighed.\n freewebnovel-cσ๓</p>
<p>It reached her mouth.Want to see more chapters? Please visit p a n d a -n o v e l .c o m</p>
<p>The incoming attack. Update faster? please come to panda-novel.c.om Channeling my mana, I struck.</p>
<p>To read more chapters please visit www.panda-novel.com</p>
<p>---Read More---</p>
<p>Table of Contents URL: https://freewebnovel.com/novel/the-authors-pov</p>
<p>https://hero-guild.example.com/board</p>
<p>He typed www.hero-guild.example.com into the search bar and waited.</p>
<p>Panda Novel Since he said that, Kevin answered.</p>
<p>Snapping his head around, Kevin suddenly asked.? Panda Novel</p>
<p>Wait...? Panda Novel</p>
<p>Her aunt once wrote a panda novel for children, and a Web Novel after that.</p>
<p>It was an enormous orc. update faster perks? google search pan.da no.vel, remember to remove punctuation His presence drew every eye.</p>
<p>Discord link : /XkXXbahPHf</p>
<p>Discord: the word hung over the guild like smoke.</p>
<p>Many readers come to novels for escape, and some visit web novel sites.</p>
<p>His demeanor reminded me of the nobles you would find in novels.</p>
<p>“Comments?” she asked.</p>
<p> ' What the…'\n</p>
<p> "Go ahead. "\n</p>
<p> --&gt; Profession : [Swordsmanship]\n</p>
<p>It was--badly done.</p>
<p> l'm sorry, l’ve done it again. L'homme était là.\n</p>
"""
    + TAIL
)


# From Reverend Insanity's fingerprinted chapters: zero-width characters hide repeats, doubled
# spaces and separators until they are stripped; repeats that are right as they are.
F = "‌"
FINGERPRINT = (
    HEAD
    + f"""
<h1>Chapter{F} {F}2291: - Fang{F} {F}Yuan{F} {F}Wins{F} {F}{F}</h1>
<p>Chapter 2260 - {F} {F}Wan{F} {F}Gu{F} {F}Chou{F} {F}{F}</p>
<p>This{F} {F}blessed{F} {F}land{F} {F}did{F} {F}not{F} {F}not{F} {F}have{F} {F}marks.{F} {F}{F}</p>
<p>He{F} {F}needed{F} {F}time{F} {F}to{F} {F}activate{F} {F}this{F} {F}move.{F}{F}Zhou{F} {F}warned{F} {F}him.{F} {F}{F}</p>
<p>If I use these too often, heaven’s will will make adjustments.</p>
<p>“Your will will pass through the earth,” he replied.</p>
<p>Each cave-in in Earth Abyss was gigantic.</p>
<p>This was the true disposition of a A grade genius!</p>
<p>“This, this this…” he stammered.</p>
<p>It would cost her her life on the altar.</p>
<p>He saw the the gate, and he will will go.</p>
<p>“Lewira laun Sawiiick! Comy tun lareon von-”</p>
"""
    + TAIL
)


def make_part_epub(
    path: Path,
    first: int,
    last: int,
    *,
    title: str = "Long Road",
    series: str = "",
    series_index: str = "",
    author: str = "Jane Doe",
    opf_dir: str = "OEBPS",
    css: str = "p{margin:0}",
    cover_page: bool = True,
    uid: str = "urn:uuid:part",
    text: dict[int, str] | None = None,
    epub: int = 3,
    numbered: bool = True,
    nested: bool = False,
) -> Path:
    """One part of a story (chapters first..last) for join tests: cover, info page, styles, nav and toc.ncx.
    nested: the contents list the chapters under the info page's entry (Lord of the Mysteries volumes)."""
    text = text or {}
    nums = range(first, last + 1)

    def label(n: int) -> str:
        return f"Chapter {n}: Part {n}" if numbered else f"The Road Goes On ({n})"

    pre = f"{opf_dir}/" if opf_dir else ""
    v3 = epub == 3
    cover_prop = ' properties="cover-image"' if v3 else ""
    items = "".join(f'<item id="c{n}" href="Text/c{n}.xhtml" media-type="application/xhtml+xml"/>' for n in nums)
    spine = "".join(f'<itemref idref="c{n}"/>' for n in nums)
    series_meta = ""
    if series:
        series_meta = f'<meta name="calibre:series" content="{series}"/>'
        series_meta += f'<meta name="calibre:series_index" content="{series_index}"/>' if series_index else ""
    opf = f"""<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="{"3.0" if v3 else "2.0"}" unique-identifier="uid">
<metadata xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:opf="http://www.idpf.org/2007/opf">
<dc:identifier id="uid">{uid}</dc:identifier><dc:title>{title}</dc:title><dc:creator>{author}</dc:creator>
<dc:language>en</dc:language>{series_meta}<meta name="cover" content="cov"/>
{'<meta property="dcterms:modified">2000-01-01T00:00:00Z</meta>' if v3 else ""}</metadata>
<manifest>{'<item id="cp" href="Text/cover.xhtml" media-type="application/xhtml+xml"/>' if cover_page else ""}
<item id="info" href="Text/Info.xhtml" media-type="application/xhtml+xml"/>
{'<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>' if v3 else ""}
<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>
<item id="cov" href="Images/cover.jpg" media-type="image/jpeg"{cover_prop}/>
<item id="css" href="Styles/s.css" media-type="text/css"/>{items}</manifest>
<spine toc="ncx">{'<itemref idref="cp"/>' if cover_page else ""}<itemref idref="info"/>{spine}</spine></package>"""
    pages = ([("Text/cover.xhtml", "Cover")] if cover_page else []) + [("Text/Info.xhtml", "Information")]
    pages += [(f"Text/c{n}.xhtml", label(n)) for n in nums]
    points = "".join(
        f'<navPoint id="p{k}" playOrder="{k}"><navLabel><text>{t}</text></navLabel><content src="{h}"/></navPoint>'
        for k, (h, t) in enumerate(pages, 1)
    )
    if nested:  # the info entry holds every chapter entry
        head, _, chapters = points.partition('<navPoint id="p' + str(len(pages) - len(nums) + 1) + '"')
        info = head.rindex("</navPoint>")
        points = head[:info] + '<navPoint id="p' + str(len(pages) - len(nums) + 1) + '"' + chapters + "</navPoint>"
    ncx = (
        '<?xml version="1.0" encoding="utf-8"?><ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">'
        f'<head><meta name="dtb:uid" content="{uid}"/></head><docTitle><text>{title}</text></docTitle>'
        f"<navMap>{points}</navMap></ncx>"
    )
    nav_links = "".join(f'<li><a href="{h}">{t}</a></li>' for h, t in pages)
    nav = HEAD + f'<nav epub:type="toc"><ol>{nav_links}</ol></nav>' + TAIL
    link = '<link rel="stylesheet" type="text/css" href="../Styles/s.css"/>'
    container = CONTAINER.replace("OEBPS/content.opf", f"{pre}content.opf")
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr(zipfile.ZipInfo("mimetype"), "application/epub+zip")
        zf.writestr("META-INF/container.xml", container, zipfile.ZIP_DEFLATED)
        zf.writestr(f"{pre}content.opf", opf, zipfile.ZIP_DEFLATED)
        zf.writestr(f"{pre}toc.ncx", ncx, zipfile.ZIP_DEFLATED)
        if v3:
            zf.writestr(f"{pre}nav.xhtml", nav, zipfile.ZIP_DEFLATED)
        if cover_page:
            zf.writestr(f"{pre}Text/cover.xhtml", COVER_PAGE, zipfile.ZIP_DEFLATED)
        zf.writestr(f"{pre}Text/Info.xhtml", HEAD + f"<h1>Information</h1><p>{title} by {author}.</p>" + TAIL)
        zf.writestr(f"{pre}Images/cover.jpg", JPEG, zipfile.ZIP_DEFLATED)
        zf.writestr(f"{pre}Styles/s.css", css, zipfile.ZIP_DEFLATED)
        for n in nums:
            body = text.get(n) or "<p>" + f"Chapter {n} words go on. " * 30 + "</p>"
            back = f'<p><a href="{f"c{n - 1}.xhtml" if n > first else ""}#top">Back</a></p>'  # same text in every part
            page = HEAD.replace("<head><title>t</title>", f"<head><title>t</title>{link}")
            zf.writestr(f"{pre}Text/c{n}.xhtml", page + f'<h1 id="top">{label(n)}</h1>{body}{back}' + TAIL)
    return path
