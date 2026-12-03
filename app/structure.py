"""Read any text PDF and expose its outline in reading order.

Headings are whatever this document prints: a line such as "Section 1.",
"Chapter 2. Scope", "Annexe A. Records", or a numbered line set larger than
the body text. The bookmark outline is used when the pages themselves show
no headings. Nothing in the result is taken from a fixed list of one deck.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

import pymupdf

from app.schemas import DeckStructure, DocumentInfo, StructureNode

MAX_PDF_BYTES = 40 * 1024 * 1024

_SECTION = re.compile(
    r"^(?:section|chapitre|chapter|part(?:ie)?|article)\s+"
    r"(\d+(?:\.\d+)*)(?:\.\s*|\s+)(.*)$",
    re.IGNORECASE,
)
_APPENDIX = re.compile(
    r"^(?:appendix|annexe|annex)\s+"
    r"([A-Za-z0-9]+(?:\.\d+)*)(?:\.\s*|\s+)?(.*)$",
    re.IGNORECASE,
)
_NUMBERED = re.compile(
    r"^(?:(\d+\.\d+(?:\.\d+)*)\s+(\S.*?)"
    r"|(\d+)[.)]\s+(\S.*?))\s*$"
)
_PIPE = re.compile(r"^\d+\s*\|\s*(.+)$")
_CONTINUATION = re.compile(r"\(\s*\d+\s*/\s*\d+\s*\)")
_DOC_CODE = re.compile(r"\b([A-Z]{2,}(?:-[A-Z0-9]+)+-\d{4})\b")
_DATE = re.compile(
    r"\b(\d{1,2}\s+"
    r"(?:January|February|March|April|May|June|July|August|September|"
    r"October|November|December|janvier|fevrier|février|mars|avril|mai|juin|"
    r"juillet|aout|août|septembre|octobre|novembre|decembre|décembre)"
    r"\s+\d{4})\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class _Line:
    text: str
    size: float
    y: float
    x: float


@dataclass
class _Heading:
    kind: str
    identifier: str | None
    title: str
    page: int
    in_header_band: bool


@dataclass
class _Draft:
    kind: str
    identifier: str | None
    title: str
    start_page: int
    parent_identifier: str | None


def extract_structure(pdf_bytes: bytes, filename: str) -> DeckStructure:
    """Return the outline of this PDF, in the order it is printed."""
    if not pdf_bytes:
        raise ValueError("The PDF is empty.")
    if len(pdf_bytes) > MAX_PDF_BYTES:
        raise ValueError("The PDF is larger than 40 MB.")

    try:
        document = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    except Exception as exc:
        raise ValueError("The file is not a readable PDF.") from exc

    try:
        if document.page_count == 0:
            raise ValueError("The PDF has no pages.")
        drafts = _drafts(document)
        nodes = _with_page_ranges(drafts, document.page_count)
        info = _document_info(document, filename)
    finally:
        document.close()

    return DeckStructure(document=info, nodes=nodes)


def _drafts(document: pymupdf.Document) -> list[_Draft]:
    pages = [_page_lines(page) for page in document]
    body_size = _body_size([line for lines in pages for line in lines])
    drafts: list[_Draft] = []
    seen: set[str] = set()
    started = False
    current_id: str | None = None
    current_title = ""

    for page_number, lines in enumerate(pages, start=1):
        height = document[page_number - 1].rect.height
        headings = _headings(lines, body_size, height, page_number)
        if not started and not headings:
            title = _prominent_title(lines)
            if title:
                drafts.append(_Draft("front_matter", None, title, page_number, None))
            continue

        page_has_body_heading = any(not heading.in_header_band for heading in headings)
        for heading in headings:
            parent = _parent_of(heading, current_id)
            added = _add(
                drafts,
                seen,
                _Draft(
                    heading.kind,
                    heading.identifier,
                    heading.title,
                    page_number,
                    parent,
                ),
            )
            if added and heading.kind == "section":
                current_id = heading.identifier
                current_title = heading.title
            started = True

        extra = _running_part(lines, height, current_title, page_has_body_heading)
        if extra is None or not started:
            continue
        kind = "appendix" if _fold(current_title) in {"appendix", "annexe", "annex"} else "subsection"
        _add(drafts, seen, _Draft(kind, None, extra, page_number, current_id))

    if not any(draft.kind in {"section", "subsection", "appendix"} for draft in drafts):
        from_outline = _from_outline(document)
        if from_outline:
            return from_outline
    return drafts


def _headings(
    lines: list[_Line], body_size: float, page_height: float, page_number: int
) -> list[_Heading]:
    found: list[_Heading] = []
    consumed: set[int] = set()
    numbered_on_page = sum(1 for line in lines if _NUMBERED.match(line.text))
    for index, line in enumerate(lines):
        if index in consumed:
            continue
        parsed = _parse_heading(line, body_size, page_height, numbered_on_page)
        if parsed is None:
            continue
        kind, identifier, title = parsed
        if not title and line.size > body_size:
            title, used = _title_after(lines, index, line.size)
            if used is not None:
                consumed.add(used)
        if not title:
            continue
        found.append(
            _Heading(
                kind,
                identifier,
                title,
                page_number,
                line.y < page_height * 0.12,
            )
        )
    return found


def _parse_heading(
    line: _Line, body_size: float, page_height: float, numbered_on_page: int
) -> tuple[str, str | None, str] | None:
    in_band = line.y < page_height * 0.12
    piped = _PIPE.match(line.text)
    if in_band and piped is not None:
        appendix = _APPENDIX.match(piped.group(1))
        if appendix is not None and _clean(appendix.group(2)):
            identifier = appendix.group(1)
            return _kind_for(identifier, "appendix"), identifier, _clean(appendix.group(2))

    section = _SECTION.match(line.text)
    if section is not None:
        identifier = section.group(1)
        return _kind_for(identifier, "section"), identifier, _clean(section.group(2))

    appendix = _APPENDIX.match(line.text)
    if appendix is not None:
        identifier = appendix.group(1)
        return "appendix", identifier, _clean(appendix.group(2))

    numbered = _NUMBERED.match(line.text)
    if (
        numbered is not None
        and numbered_on_page < 4
        and line.size > body_size
        and len(line.text) <= 140
    ):
        identifier = numbered.group(1) or numbered.group(3)
        title = _clean(numbered.group(2) or numbered.group(4))
        return _kind_for(identifier, "section"), identifier, title
    return None


def _kind_for(identifier: str, top_kind: str) -> str:
    if "." in identifier and top_kind == "section":
        return "subsection"
    return top_kind


def _title_after(lines: list[_Line], index: int, heading_size: float) -> tuple[str, int | None]:
    for later, line in enumerate(lines[index + 1 :], start=index + 1):
        if _SECTION.match(line.text) or _APPENDIX.match(line.text):
            break
        if line.size < heading_size * 0.55:
            continue
        if re.fullmatch(r"\d+", line.text):
            continue
        return line.text, later
    return "", None


def _running_part(
    lines: list[_Line],
    page_height: float,
    current_title: str,
    page_has_body_heading: bool,
) -> str | None:
    if page_has_body_heading:
        return None
    for line in lines:
        if line.y >= page_height * 0.12:
            continue
        piped = _PIPE.match(line.text)
        if piped is None:
            continue
        title = _CONTINUATION.sub("", piped.group(1))
        title = _clean(title)
        if not title or _APPENDIX.match(title):
            return None
        if _CONTINUATION.search(piped.group(1)):
            return None
        if current_title and _fold(title) == _fold(current_title):
            return None
        return title
    return None


def _parent_of(heading: _Heading, current_section: str | None) -> str | None:
    if heading.kind == "section":
        return None
    if heading.identifier and "." in heading.identifier:
        return heading.identifier.split(".", 1)[0]
    return current_section


def _add(drafts: list[_Draft], seen: set[str], draft: _Draft) -> bool:
    if draft.identifier is not None:
        if draft.identifier in seen:
            return False
        seen.add(draft.identifier)
    drafts.append(draft)
    return True


def _prominent_title(lines: list[_Line]) -> str | None:
    if not lines:
        return None
    largest = max(line.size for line in lines)
    banner = [line for line in lines if line.size >= largest * 0.9]
    banner.sort(key=lambda line: (line.y, line.x))
    if len(banner) > 1 and largest >= 24:
        return _clean(" ".join(line.text for line in banner))
    return banner[0].text


def _from_outline(document: pymupdf.Document) -> list[_Draft]:
    drafts: list[_Draft] = []
    current_section: str | None = None
    for level, title, page in document.get_toc():
        cleaned = _clean(title)
        if not cleaned:
            continue
        appendix = _APPENDIX.match(cleaned)
        if level == 1 and appendix is not None:
            drafts.append(
                _Draft("appendix", appendix.group(1), _clean(appendix.group(2)) or cleaned, page, None)
            )
            current_section = appendix.group(1)
            continue
        if level == 1:
            identifier = _leading_number(cleaned)
            drafts.append(_Draft("section", identifier, cleaned, page or 1, None))
            current_section = identifier or cleaned
            continue
        identifier = _leading_number(cleaned)
        drafts.append(
            _Draft("subsection", identifier, cleaned, page or 1, current_section)
        )
    return drafts


def _leading_number(title: str) -> str | None:
    match = re.match(r"^(\d+(?:\.\d+)*)[.)\s]", title)
    if match is None:
        return None
    return match.group(1)


def _with_page_ranges(drafts: list[_Draft], page_count: int) -> list[StructureNode]:
    nodes: list[StructureNode] = []
    for order, draft in enumerate(drafts, start=1):
        nodes.append(
            StructureNode(
                order=order,
                kind=draft.kind,  # type: ignore[arg-type]
                identifier=draft.identifier,
                title=draft.title,
                start_page=max(draft.start_page, 1),
                end_page=max(draft.start_page, 1),
                parent_identifier=draft.parent_identifier,
            )
        )
    _assign_end_pages(nodes, page_count)
    return nodes


def _assign_end_pages(nodes: list[StructureNode], page_count: int) -> None:
    top_levels = [node for node in nodes if node.parent_identifier is None]
    for index, node in enumerate(top_levels):
        next_start = top_levels[index + 1].start_page if index + 1 < len(top_levels) else None
        node.end_page = _end_page(node.start_page, next_start, page_count)
    for index, node in enumerate(nodes):
        if node.parent_identifier is None:
            continue
        next_start = nodes[index + 1].start_page if index + 1 < len(nodes) else None
        node.end_page = _end_page(node.start_page, next_start, page_count)


def _end_page(start_page: int, next_start: int | None, page_count: int) -> int:
    if next_start is None:
        return page_count
    if next_start <= start_page:
        return start_page
    return next_start - 1


def _document_info(document: pymupdf.Document, filename: str) -> DocumentInfo:
    metadata = document.metadata or {}
    title = (metadata.get("title") or "").strip() or None
    standard_id = None
    issued_on = None
    for page_index in range(min(document.page_count, 2)):
        for line in _page_lines(document[page_index]):
            if standard_id is None:
                found = _DOC_CODE.search(line.text)
                if found:
                    standard_id = found.group(1)
            if issued_on is None:
                found = _DATE.search(line.text)
                if found:
                    issued_on = found.group(1).upper()
        if standard_id and issued_on:
            break
    return DocumentInfo(
        filename=filename,
        title=title,
        standard_id=standard_id,
        issued_on=issued_on,
        page_count=document.page_count,
    )


def _page_lines(page: pymupdf.Page) -> list[_Line]:
    limit = page.rect.height * 0.92
    lines: list[_Line] = []
    for block in page.get_text("dict")["blocks"]:
        if block.get("type") != 0:
            continue
        for raw_line in block["lines"]:
            spans = raw_line["spans"]
            text = _clean("".join(span["text"] for span in spans))
            if not text:
                continue
            top = float(raw_line["bbox"][1])
            if top >= limit:
                continue
            lines.append(
                _Line(
                    text=text,
                    size=float(spans[0]["size"]),
                    y=top,
                    x=float(raw_line["bbox"][0]),
                )
            )
    lines.sort(key=lambda line: (line.y, line.x))
    return lines


def _body_size(lines: list[_Line]) -> float:
    pool = [line for line in lines if len(line.text) >= 40] or lines
    if not pool:
        return 11
    buckets: dict[float, int] = {}
    for line in pool:
        key = round(line.size * 2) / 2
        buckets[key] = buckets.get(key, 0) + 1
    return max(buckets, key=buckets.get)


def _fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    without_marks = "".join(char for char in decomposed if not unicodedata.combining(char))
    return without_marks.casefold().strip()


def _clean(text: str) -> str:
    return " ".join(text.split())
