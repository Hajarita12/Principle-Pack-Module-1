"""Read the text of a document that will be evaluated against a saved pack."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path
from xml.etree import ElementTree

import pymupdf


class DocumentTextError(ValueError):
    """The file cannot be read as a document."""


def read_document(filename: str, data: bytes) -> str:
    """Return the document text. PDF, Word and plain text are accepted."""
    if not data:
        raise DocumentTextError(f"{_name(filename)} is empty.")
    suffix = Path(filename).suffix.lower()
    if suffix == ".pdf":
        text = _pdf(data)
    elif suffix == ".docx":
        text = _docx(data)
    elif suffix in {".txt", ".md"}:
        text = _plain(data)
    else:
        raise DocumentTextError("Use a PDF, a Word document, or a text file.")
    if not text.strip():
        raise DocumentTextError(f"{_name(filename)} has no text to evaluate.")
    return text


def _name(filename: str) -> str:
    return Path(filename).name or "This document"


def _pdf(data: bytes) -> str:
    try:
        document = pymupdf.open(stream=data, filetype="pdf")
    except Exception as exc:
        raise DocumentTextError("This PDF could not be read.") from exc
    try:
        return "\n".join(page.get_text() for page in document)
    finally:
        document.close()


def _docx(data: bytes) -> str:
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
        xml = archive.read("word/document.xml")
    except (zipfile.BadZipFile, KeyError) as exc:
        raise DocumentTextError("This Word document could not be read.") from exc
    root = ElementTree.fromstring(xml)
    paragraphs: list[str] = []
    for node in root.iter():
        if _local(node.tag) != "p":
            continue
        parts: list[str] = []
        for child in node.iter():
            if _local(child.tag) == "t" and child.text:
                parts.append(child.text)
            elif _local(child.tag) == "tab":
                parts.append(" ")
        line = "".join(parts).strip()
        if line:
            paragraphs.append(line)
    return "\n".join(paragraphs)


def _plain(data: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise DocumentTextError("This text file could not be read.")


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]
