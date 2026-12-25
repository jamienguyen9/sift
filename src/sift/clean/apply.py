"""Apply the issues the user selected to the parsed book (text edits, then block edits)."""

from __future__ import annotations

from collections import defaultdict
from typing import TYPE_CHECKING, Callable, Iterable, Optional, cast

from lxml import etree

from sift.clean.headings import clean_heading, label_target
from sift.clean.issues import TEXT_OPS, Finding, Issue, Op
from sift.clean.notes import note_body
from sift.clean.rulefix import RULE_ID, resolve, still_removes
from sift.common.textutil import NOT_XML, stray_zero_width, strip_zero_width
from sift.epub.book import EpubBook, Paragraph
from sift.epub.prune import remove_documents
from sift.epub.xmlutil import join_target, local, removable, seg_get, seg_set

if TYPE_CHECKING:
    from sift.checkers.typography import StraightQuotes

NOTE_MARK = "\ue000"  # private use: where a footnote reference goes, for the moment between two steps
OPS_NS = "http://www.idpf.org/2007/ops"


def apply_text_edits(para: Paragraph, items: list[Issue], skipped: list[str]) -> list[Issue]:
    """Apply text edits to one paragraph, last one first, and write each piece back to its own text node."""
    for seg in para.segments:  # give up if the page text changed since the scan
        if seg.attr and seg_get(seg.el, seg.attr) != para.text[seg.start : seg.end]:
            skipped.extend(f"{para.doc.href} ¶{para.index + 1}: text changed since scan, skipped" for _ in items)
            return []
    text = para.text
    owners = [k for k, s in enumerate(para.segments) for _ in range(s.end - s.start)]
    real = lambda o: para.segments[o].attr is not None  # noqa: E731
    floor, done, edits = len(text) + 1, [], []
    # From the end backwards, so text before `floor` is still exactly as scanned
    for it in sorted(items, key=lambda i: (i.f.start, i.f.end), reverse=True):
        s, e, rep = it.f.start, it.f.end, NOT_XML.sub("", it.replacement or "")  # typed or rule text
        if it.f.op == Op.FOOTNOTE and it.custom is None:
            rep = NOTE_MARK  # add_footnotes puts the note's number here
        if e > floor or text[s:e] != it.original or not all(real(o) for o in owners[s:e]):
            skipped.append(f"{para.doc.href} ¶{para.index + 1}: overlapping edit skipped ({it.f.group})")
            continue
        owner = 0
        if rep:
            cands = (
                [o for o in owners[s:e] if real(o)]
                or [o for o in owners[max(s - 1, 0) : s] if real(o)]
                or [o for o in owners[e : e + 1] if real(o)]
            )
            if not cands:
                skipped.append(f"{para.doc.href} ¶{para.index + 1}: no text node to hold the fix")
                continue
            owner = cands[0]
        edits.append((s, e, rep, owner))
        floor = s
        done.append(it)
    chars: list[str] = []
    new_owners: list[int] = []
    pos = 0
    for s, e, rep, owner in reversed(edits):  # one pass: splicing per edit was quadratic
        chars.extend(text[pos:s])
        new_owners.extend(owners[pos:s])
        chars.extend(rep)
        new_owners.extend([owner] * len(rep))
        pos = e
    chars.extend(text[pos:])
    new_owners.extend(owners[pos:])
    buf: dict[int, list[str]] = defaultdict(list)
    for ch, o in zip(chars, new_owners):
        buf[o].append(ch)
    for k, seg in enumerate(para.segments):
        if seg.attr:
            seg_set(seg.el, seg.attr, "".join(buf.get(k, [])))
    return done


def _sync_labels(applied: list[Issue], book: EpubBook) -> None:
    """Keep contents labels matching their chapter titles after the titles were fixed: a label
    that matched (or was fixed to match) takes the title as it reads now."""
    fixed = {id(i.para) for i in applied if i.checker.id == "toc_label"}
    by_href = {d.href: d for d in book.docs}
    for href in book.toc_docs:
        toc = by_href.get(href)
        for label in toc.paragraphs if toc is not None else []:
            if not label.meta or label.role:
                continue
            heading = label_target(book, label, by_href)
            segs = [(s.el, s.attr) for s in label.segments if s.attr]
            if heading is None or len(segs) != 1 or not heading.doc.dirty:
                continue
            if id(label) not in fixed and label.text.strip() != clean_heading(heading.text):
                continue  # it differed on purpose (or the user left it): leave it
            live = clean_heading("".join(heading.block.itertext()))
            el, attr = segs[0]
            if live and seg_get(el, attr) != live:
                seg_set(el, attr, live)
                label.doc.dirty = True


def _span_like(el: etree._Element, **attrib: str) -> etree._Element:
    """Make an empty <span> in the same namespace as el."""
    ns = etree.QName(el).namespace
    return etree.Element(f"{{{ns}}}span" if ns else "span", attrib)


def merge_next(para: Paragraph) -> bool:
    """Append the next <p>'s content to this one; keep its id as an empty anchor."""
    cur, nxt, paras = para.block, join_target(para.block), para.doc.paragraphs
    if nxt is None or para.index + 1 >= len(paras) or nxt is not paras[para.index + 1].block:
        return False  # the paragraph checked at scan time is gone (e.g. removed by another fix)
    tail_holder = cur[-1] if len(cur) else None
    end = ((tail_holder.tail if tail_holder is not None else cur.text) or "").rstrip() + " "
    start = (nxt.text or "").lstrip()
    if nxt.get("id"):
        if tail_holder is not None:
            tail_holder.tail = end
        else:
            cur.text = end
        anchor = _span_like(cur, id=nxt.get("id"))
        anchor.tail = start
        cur.append(anchor)
    elif tail_holder is not None:
        tail_holder.tail = end + start
    else:
        cur.text = end + start
    for child in list(nxt):
        cur.append(child)
    nxt.getparent().remove(nxt)
    return True


def remove_title_line(heading: Paragraph) -> bool:
    """Remove the line under a heading that took its title (Op.RETITLE). True if it is gone."""
    paras = heading.doc.paragraphs
    line = paras[heading.index + 1].block if heading.index + 1 < len(paras) else None
    if line is None or line.getparent() is None:
        return True  # already removed by another fix
    return line is heading.block.getnext() and remove_block(line)


def _going(structural: list[Issue], applied: list[Issue]) -> set[etree._Element]:
    """Blocks a picked removal or retitle will delete: joining them would take the other's text too."""
    gone = {i.para.block for i in structural if i.f.op == Op.REMOVE_BLOCK}
    for i in applied:
        if i.f.op == Op.RETITLE:
            gone.update(p.block for p in i.para.doc.paragraphs[i.para.index + 1 : i.para.index + 2])
    return gone


def add_footnotes(
    notes: list[Issue], epub3: bool, skipped: list[str], absorbed: dict[etree._Element, etree._Element]
) -> None:
    """Put each cut note at the end of its chapter, numbered, linked both ways from where it was."""
    by_doc: dict[int, list[Issue]] = defaultdict(list)
    for i in notes:
        by_doc[id(i.para.doc)].append(i)
    for items in by_doc.values():
        doc = items[0].para.doc
        body = next(doc.tree.getroot().iter("{*}body"), None)
        ids = {el.get("id") for el in doc.tree.getroot().iter() if el.get("id")}
        k = 0
        for i in sorted(items, key=lambda i: (i.para.index, i.f.start)):
            block = i.para.block
            while block in absorbed:  # joined to an earlier paragraph: the mark went with it
                block = absorbed[block]
            if doc.tree.getroot() not in block.iterancestors():  # still in the page?
                continue  # its paragraph was removed too (a weaker check's pick): the note goes with it
            spot = _take_mark(block)
            if spot is None or body is None:
                skipped.append(f"{doc.href} ¶{i.para.index + 1}: translator's note kept in the text")
                continue
            k += 1
            while f"sift-tn{k}" in ids or f"sift-tnref{k}" in ids:
                k += 1
            html5 = epub3 and not doc.html
            ref = _note_ref(block, spot, k, html5)
            attrib = {"id": f"sift-tn{k}", "class": "footnote"}
            note = _make(body, "aside", "footnote", **attrib) if html5 else _make(body, "div", **attrib)
            p = _make(note, "p")
            back = _make(p, "a", href=f"#{ref}")
            back.text, back.tail = f"{k}.", " " + note_body(i.original)
            body.append(note)


def _make(parent: etree._Element, tag: str, epub_type: str = "", **attrib: str) -> etree._Element:
    """A new child of parent in parent's namespace; epub_type sets epub:type (EPUB 3)."""
    ns = etree.QName(parent).namespace
    el = etree.SubElement(
        parent, f"{{{ns}}}{tag}" if ns else tag, attrib, nsmap={"epub": OPS_NS} if epub_type else None
    )
    if epub_type:
        el.set(f"{{{OPS_NS}}}type", epub_type)
    return el


def _take_mark(block: etree._Element) -> Optional[tuple[etree._Element, str, int]]:
    """Find and remove NOTE_MARK under block: (element, 'text' or 'tail', offset)."""
    for el in block.iter():
        for attr in ("text", "tail") if el is not block else ("text",):
            v = getattr(el, attr)
            if v and NOTE_MARK in v:
                k = v.index(NOTE_MARK)
                setattr(el, attr, v[:k] + v[k + 1 :])
                return el, attr, k
    return None


def _note_ref(block: etree._Element, spot: tuple[etree._Element, str, int], k: int, epub3: bool) -> str:
    """A superscript link to note k where the mark was; a note that was a whole paragraph is
    removed and its link goes at the end of the paragraph before it. Returns the link's id."""
    el, attr, at = spot
    prev = block.getprevious()
    if not "".join(block.itertext()).strip() and prev is not None and removable(block) and local(prev.tag) == "p":
        remove_block(block)
        el, attr, at = prev, "text", len(prev.text or "")
        if len(prev):
            el, attr, at = prev[-1], "tail", len(prev[-1].tail or "")
    v = getattr(el, attr) or ""
    setattr(el, attr, v[:at])
    parent, place = (el, 0) if attr == "text" else (el.getparent(), el.getparent().index(el) + 1)
    sup = _make(parent, "sup")
    parent.insert(place, sup)  # moves it from the end to the mark
    sup.tail = v[at:] or None
    a = _make(sup, "a", "noteref" if epub3 else "", href=f"#sift-tn{k}", id=f"sift-tnref{k}")
    a.text = str(k)
    return a.get("id")


def remove_block(el: etree._Element) -> bool:
    """Delete a block element, keeping any text after it."""
    parent = el.getparent()
    if parent is None or not removable(el):
        return False
    if el.tail:  # keep tail text
        prev = el.getprevious()
        if prev is not None:
            prev.tail = (prev.tail or "") + el.tail
        else:
            parent.text = (parent.text or "") + el.tail
    parent.remove(el)
    return True


def remove_meta(el: etree._Element) -> bool:
    """Delete a package metadata entry and the <meta refines> about it."""
    parent = el.getparent()
    if parent is None:
        return False
    if el.get("id"):
        for m in list(parent):
            if m.get("refines") == f"#{el.get('id')}":
                parent.remove(m)
    parent.remove(el)
    return True


def _expand_quotes(choice: Issue, book: EpubBook, by_para: dict[int, tuple[Paragraph, list[Issue]]]) -> None:
    """The book-wide 'straight to curly quotes' choice as one edit per quote. A quote inside
    another chosen edit (a watermark being cut, a typed fix) is left to that edit; a chosen
    space fix on the same quote ('me! " he said') takes the curly form."""
    for doc in book.docs:
        for para in doc.paragraphs:
            chosen = by_para.setdefault(id(para), (para, []))[1]
            same = {
                (i.f.start, i.f.end): k
                for k, i in enumerate(chosen)
                if i.checker.id == choice.checker.id and i.custom is None
            }
            picked = range(len(chosen))  # the user's own edits (few); not the conversions added below
            for f in cast("StraightQuotes", choice.checker).conversions(para):
                k = same.get((f.start, f.end))
                if k is not None:
                    chosen[k] = Issue(chosen[k].id, chosen[k].checker, para, f, chosen[k].original, True)
                    continue
                hit = [k for k in picked if f.start < chosen[k].f.end and chosen[k].f.start < f.end]
                if not hit:
                    chosen.append(Issue(-1, choice.checker, para, f, para.text[f.start : f.end], True))
                elif len(hit) == 1:
                    chosen[hit[0]] = _curl_inside(chosen[hit[0]], f, para.text)
            if not chosen:
                del by_para[id(para)]


def _curl_inside(edit: Issue, quote: Finding, text: str) -> Issue:
    """Curl a quote inside another fix ('"Damnation.â€™' -> '“Damnation.’') when that fix keeps
    the text before it as it was; else leave the fix alone."""
    rep, s = edit.f.replacement, edit.f.start
    if edit.custom is not None or edit.f.op not in TEXT_OPS or rep is None or quote.replacement is None:
        return edit
    if quote.end - quote.start != 1:
        return edit
    o = quote.start - s
    if rep[:o] != text[s : quote.start] or rep[o : o + 1] != text[quote.start]:
        return edit
    f = edit.f._replace(replacement=rep[:o] + quote.replacement + rep[o + 1 :])
    return Issue(edit.id, edit.checker, edit.para, f, edit.original, edit.default)


def _apply_structural(
    structural: list[Issue], applied: list[Issue], skipped: list[str]
) -> dict[etree._Element, etree._Element]:
    """Merge or remove whole paragraphs and metadata entries, last first (so paragraph numbers hold).
    Returns each joined-away block and the block that took its content."""
    absorbed: dict[etree._Element, etree._Element] = {}
    going = _going(structural, applied)

    def join(i: Issue) -> bool:
        pair = i.para.doc.paragraphs[i.para.index : i.para.index + 2]
        return not any(p.block in going for p in pair) and merge_next(i.para)

    order = {d.href: k for k, d in enumerate({i.para.doc.href: i.para.doc for i in structural}.values())}
    actions: dict[str, Callable[[Issue], bool]] = {
        Op.MERGE_NEXT: join,
        Op.REMOVE_META: lambda i: remove_meta(i.para.block),
        Op.REMOVE_BLOCK: lambda i: remove_block(i.para.block),
    }
    for i in sorted(structural, key=lambda i: (order[i.para.doc.href], i.para.index), reverse=True):
        action = actions.get(i.f.op)
        if action is None:  # never guess: an op without a handler changes nothing
            skipped.append(f"{i.para.doc.href} ¶{i.para.index + 1}: no way to apply {i.f.op!r}")
            continue
        ok = action(i)
        if ok:
            i.para.doc.dirty = True
            applied.append(i)
            if i.f.op == Op.MERGE_NEXT:
                absorbed[i.para.doc.paragraphs[i.para.index + 1].block] = i.para.block
        else:
            skipped.append(f"{i.para.doc.href} ¶{i.para.index + 1}: could not {i.f.op}")
    return absorbed


def _partition(issues: Iterable[Issue]) -> tuple[dict[int, tuple[Paragraph, list[Issue]]], list[Issue]]:
    """The fixable issues as (text edits by paragraph, structural ops)."""
    by_para: dict[int, tuple[Paragraph, list[Issue]]] = {}
    structural: list[Issue] = []
    issues = [i for i in issues if i.fixable]
    cut = {(id(i.para), i.f.start, i.f.end) for i in issues if i.f.op in (Op.REPLACE, Op.REMOVE_BLOCK)}
    for i in issues:
        if i.f.op == Op.FOOTNOTE and (id(i.para), i.f.start, i.f.end) in cut:
            continue  # removing the note was picked too: that wins
        if i.f.op in TEXT_OPS:
            by_para.setdefault(id(i.para), (i.para, []))[1].append(i)
        else:
            structural.append(i)
    return by_para, structural


def _strip_invisible(strips: list[Issue], applied: list[Issue]) -> None:
    """Remove stray zero-width characters, one pass per paragraph."""
    for i in strips:
        changed = False
        text = i.para.text
        stray = set(stray_zero_width(text))  # judged on the whole paragraph: 'was\ufeff<em>\u2014</em>' keeps it
        for seg in i.para.segments:
            if seg.attr:
                v = seg_get(seg.el, seg.attr)
                if v == text[seg.start : seg.end]:
                    clean = "".join(ch for k, ch in enumerate(v, seg.start) if k not in stray)
                else:  # changed by a text edit just now: judge it on its own
                    clean = strip_zero_width(v)  # joiners inside emoji stay
                if clean != v:
                    seg_set(seg.el, seg.attr, clean)
                    changed = True
        if changed:
            i.para.doc.dirty = True
            applied.append(i)


def _remove_title_lines(applied: list[Issue], skipped: list[str]) -> None:
    """Drop the title line a heading took. Runs late: another fix may already have removed it."""
    for i in sorted((i for i in applied if i.f.op == Op.RETITLE), key=lambda i: i.para.index, reverse=True):
        if not remove_title_line(i.para):
            skipped.append(f"{i.para.doc.href} ¶{i.para.index + 2}: title line kept (it changed)")


def _remove_chapters(docs: list[Issue], book: Optional[EpubBook], applied: list[Issue], skipped: list[str]) -> None:
    """Remove whole chapter files. Runs last: other fixes may touch these pages."""
    if docs and book is None:
        skipped.extend(f"{i.para.doc.href}: chapter not removed (no book given)" for i in docs)
    elif docs and book is not None:
        remove_documents(book, {i.para.doc.href for i in docs})
        applied.extend(docs)


def _check_removals(
    structural: list[Issue], by_para: dict[int, tuple[Paragraph, list[Issue]]], skipped: list[str]
) -> list[Issue]:
    """Drop rule removals that only matched with a fix you then left unpicked."""
    kept = []
    for i in structural:
        if i.checker.id == RULE_ID and not still_removes(i, by_para.get(id(i.para), (i.para, []))[1]):
            skipped.append(f"{i.para.doc.href} ¶{i.para.index + 1}: rule “{i.f.group}” no longer matches, skipped")
        else:
            kept.append(i)
    return kept


def apply_fixes(issues: Iterable[Issue], book: Optional[EpubBook] = None) -> tuple[list[Issue], list[str]]:
    """Apply the chosen issues. Returns (applied issues, skip messages).
    Pass book when removing whole chapters: the spine and contents need updating."""
    applied: list[Issue] = []
    skipped: list[str] = []
    by_para, structural = _partition(issues)
    structural = _check_removals(structural, by_para, skipped)
    quotes = [i for i in structural if i.f.op == Op.CONVERT_QUOTES]
    structural = [i for i in structural if i.f.op != Op.CONVERT_QUOTES]
    if quotes and book is None:
        skipped.append("quotes not converted (no book given)")
    elif quotes and book is not None:
        _expand_quotes(quotes[0], book, by_para)
    for para, items in by_para.values():
        edits, carried = resolve(para, items, skipped)
        done = apply_text_edits(para, edits, skipped)
        if done:
            para.doc.dirty = True
            for i in done:  # report what you picked, not the combined edit
                applied.extend(carried.get(id(i), [i]))
    strips = [i for i in structural if i.f.op == Op.STRIP_INVISIBLE]
    structural = [i for i in structural if i.f.op != Op.STRIP_INVISIBLE]  # one pass: list.remove was quadratic
    _strip_invisible(strips, applied)
    if book is not None:
        _sync_labels(applied, book)
    docs = [i for i in structural if i.f.op == Op.REMOVE_DOC]
    structural = [i for i in structural if i.f.op != Op.REMOVE_DOC]
    absorbed = _apply_structural(structural, applied, skipped)
    notes = [i for i in applied if i.f.op == Op.FOOTNOTE]
    if notes:
        add_footnotes(notes, book is not None and book.epub_version.startswith("3"), skipped, absorbed)
    _remove_title_lines(applied, skipped)
    _remove_chapters(docs, book, applied, skipped)
    return applied, skipped
