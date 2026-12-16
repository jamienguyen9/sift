"""Embedded-font obfuscation (EPUB OCF): font bytes are XOR-ed with a key made from the book's id,
so a book that gets a new id (a split volume) must re-key its fonts or readers can't use them."""

from __future__ import annotations

import hashlib
import re
from typing import Optional

from lxml import etree

from sift.epub.book import EpubBook, xml_parser

IDPF = "http://www.idpf.org/2008/embedding"  # key: SHA-1 of the unique identifier, first 1040 bytes
ADOBE = "http://ns.adobe.com/pdf/enc#RC"  # key: the urn:uuid identifier's 16 bytes, first 1024 bytes
ENC_NS = "http://www.w3.org/2001/04/xmlenc#"
OPF_NS = "http://www.idpf.org/2007/opf"
DC_NS = "http://purl.org/dc/elements/1.1/"
LENGTH = {IDPF: 1040, ADOBE: 1024}


def obfuscated_fonts(book: EpubBook) -> dict[str, str]:
    """{zip entry: algorithm} for the fonts listed in META-INF/encryption.xml."""
    raw = book.data.get("META-INF/encryption.xml")
    if not raw:
        return {}
    try:
        root = etree.fromstring(raw, xml_parser())
    except etree.XMLSyntaxError:
        return {}
    found = {}
    for ed in root.iter(f"{{{ENC_NS}}}EncryptedData"):
        method, ref = ed.find(f"{{{ENC_NS}}}EncryptionMethod"), ed.find(f".//{{{ENC_NS}}}CipherReference")
        if method is not None and ref is not None and method.get("Algorithm") in LENGTH:
            found[ref.get("URI", "")] = method.get("Algorithm")
    return found


def font_keys(book: EpubBook) -> dict[str, Optional[bytes]]:
    """The current key for each algorithm (None if the book has no fitting identifier)."""
    root = book.opf_doc().tree.getroot()
    ids = root.findall(f".//{{{DC_NS}}}identifier")
    main = next((i for i in ids if i.get("id") == root.get("unique-identifier")), None)
    uid = re.sub(r"[\x20\x09\x0d\x0a]", "", main.text or "") if main is not None else ""
    uuid_id = next((i.text.strip() for i in ids if (i.text or "").strip().lower().startswith("urn:uuid:")), "")
    try:
        adobe = bytes.fromhex(uuid_id[9:].replace("-", "")) if uuid_id else None
    except ValueError:
        adobe = None
    adobe = adobe if adobe and len(adobe) == 16 else None  # not a real uuid: no usable key
    return {IDPF: hashlib.sha1(uid.encode()).digest() if uid else None, ADOBE: adobe}


def _xor(data: bytes, key: bytes, length: int) -> bytes:
    head = bytes(b ^ key[k % len(key)] for k, b in enumerate(data[:length]))
    return head + data[length:]


def rekey_fonts(
    book: EpubBook, old: dict[str, Optional[bytes]], new: dict[str, Optional[bytes]], only: Optional[set[str]] = None
) -> None:
    """Re-obfuscate fonts after the identifier changed from old keys to new keys (only these fonts, if given)."""
    for name, algorithm in obfuscated_fonts(book).items():
        if only is not None and name not in only:
            continue
        before, after = old.get(algorithm), new.get(algorithm)
        if name in book.data and before and after and before != after:
            plain = _xor(book.data[name], before, LENGTH[algorithm])
            book.data[name] = _xor(plain, after, LENGTH[algorithm])
