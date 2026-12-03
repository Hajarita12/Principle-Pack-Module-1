"""Expose each definition and each principle printed in a PDF.

Two layouts are read, whichever the document uses. A table whose column
heading means "definition" or "principle" (in English or French). Or a
heading that is itself that word, followed by identified entries. The same
identifier can be printed twice: each printing stays its own item.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

import pymupdf

from app.schemas import SourceItem
from app.structure import MAX_PDF_BYTES

_IDENTIFIER = re.compile(r"^(?:[A-Za-z]+\d+|\d+\.\d+)(?:\s+\([^)]+\))?$")
_SUFFIX = re.compile(r"^\([^)]+\)$")
_INLINE = re.compile(r"^((?:[A-Za-z]+\d+|\d+\.\d+))\s+(.+)$")
_PROSE_ITEM = re.compile(r"^((?:[A-Za-z]+\d+|\d+\.\d+)(?:\s+\([^)]+\))?)\s+(.+)$")
_STRUCTURAL = re.compile(
    r"^(?:section|chapitre|chapter|part(?:ie)?|article|appendix|annexe|annex)\s+\S",
    re.IGNORECASE,
)
_CONTINUATION = re.compile(r"\(\s*\d+\s*/\s*\d+\s*\)")

_BODY_LABELS = {
    "definition": "definition",
    "definitions": "definition",
    "principe": "principle",
    "principes": "principle",
    "principle": "principle",
    "principles": "principle",
}
_ROLE_LABELS = {
    "id": "id",
    "identifiant": "id",
    "no": "id",
    "numero": "id",
    "concept": "concept",
    "terme": "concept",
    "term": "concept",
    "nom": "concept",
    "reference": "reference",
    "source": "reference",
}
_ITEM_HEADINGS = {
    "definition": "definition",
    "definitions": "definition",
    "principe": "principle",
    "principes": "principle",
    "principle": "principle",
    "principles": "principle",
}


@dataclass(frozen=True)
class _Fragment:
    text: str
    x: float
    y: float
    size: float
    page: int


@dataclass
class _Region:
    kind: str
    anchors: dict[str, float]
    header_y: float
    rows: list[list[_Fragment]] = field(default_factory=list)


@dataclass
class _Draft:
    kind: str
    identifier: str
    concept: str | None
    page: int
    wording: list[str] = field(default_factory=list)
    reference: list[str] = field(default_factory=list)


def extract_items(pdf_bytes: bytes) -> tuple[list[SourceItem], list[SourceItem]]:
    """Return definitions and principles in the order they are printed."""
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
        definitions: list[_Draft] = []
        principles: list[_Draft] = []
        prose_kind: str | None = None
        prose_item: _Draft | None = None
        for page_index in range(document.page_count):
            fragments = _fragments(document[page_index], page_index + 1)
            floor = _text_floor(fragments)
            regions = _regions(fragments)
            for region in regions:
                _read_region(region, definitions, principles, floor)
            prose_kind, prose_item = _read_prose(
                fragments,
                _spans(regions),
                floor,
                prose_kind,
                prose_item,
                definitions,
                principles,
            )
    finally:
        document.close()

    return _finish(definitions), _finish(principles)


def _read_region(
    region: _Region,
    definitions: list[_Draft],
    principles: list[_Draft],
    floor: float,
) -> None:
    items = definitions if region.kind == "definition" else principles
    current: _Draft | None = None
    opened_here = False
    separate_id = "id" in region.anchors

    for row in region.rows:
        for fragment in sorted(row, key=lambda item: item.x):
            if fragment.size < floor:
                continue
            column = _nearest(fragment.x, region.anchors)
            if column is None:
                continue
            if column == "id" and _IDENTIFIER.match(fragment.text):
                current = _Draft(region.kind, fragment.text, None, fragment.page)
                items.append(current)
                opened_here = True
                continue
            if column == "id" and current is not None and _SUFFIX.match(fragment.text):
                current.identifier = f"{current.identifier} {fragment.text}"
                continue
            if (
                column == "concept"
                and region.kind == "definition"
                and not separate_id
                and len(fragment.text) >= 3
                and "." not in fragment.text
            ):
                current = _Draft(
                    region.kind, fragment.text, fragment.text, fragment.page
                )
                items.append(current)
                opened_here = True
                continue
            if column == "concept" and current is not None and current.concept is None:
                current.concept = fragment.text
                continue
            if column == "body":
                inline = _INLINE.match(fragment.text)
                if (
                    inline is not None
                    and not separate_id
                    and abs(fragment.x - region.anchors["body"]) <= 24
                ):
                    current = _Draft(region.kind, inline.group(1), None, fragment.page)
                    current.wording.append(inline.group(2))
                    items.append(current)
                    opened_here = True
                    continue
                if current is None and region.kind == "principle" and not opened_here:
                    current = principles[-1] if principles else None
                if current is None:
                    continue
                current.wording.append(fragment.text)
                continue
            if column == "reference" and current is not None:
                current.reference.append(fragment.text)


def _read_prose(
    fragments: list[_Fragment],
    spans: list[tuple[float, float]],
    floor: float,
    prose_kind: str | None,
    prose_item: _Draft | None,
    definitions: list[_Draft],
    principles: list[_Draft],
) -> tuple[str | None, _Draft | None]:
    """Read identified entries that follow a Definitions or Principles heading."""
    for fragment in sorted(fragments, key=lambda item: (item.y, item.x)):
        if fragment.size < floor or _covered(fragment.y, spans):
            continue
        heading = _item_heading(fragment.text)
        if heading is not None and _stands_alone(fragment, fragments):
            prose_kind = heading
            prose_item = None
            continue
        if _STRUCTURAL.match(fragment.text):
            prose_kind = None
            prose_item = None
            continue
        if prose_kind is None:
            continue
        opened = _PROSE_ITEM.match(fragment.text)
        if opened is not None:
            prose_item = _Draft(prose_kind, opened.group(1), None, fragment.page)
            rest = opened.group(2).strip()
            if "." not in rest and len(rest) <= 80:
                prose_item.concept = rest
            else:
                prose_item.wording.append(rest)
            _bucket(prose_kind, definitions, principles).append(prose_item)
            continue
        if prose_item is not None:
            prose_item.wording.append(fragment.text)
    return prose_kind, prose_item


def _bucket(kind: str, definitions: list[_Draft], principles: list[_Draft]) -> list[_Draft]:
    return definitions if kind == "definition" else principles


def _regions(fragments: list[_Fragment]) -> list[_Region]:
    regions: list[_Region] = []
    current: _Region | None = None
    for row in _rows(fragments):
        header = _header(row)
        if header is not None:
            kind, anchors = header
            current = _Region(kind, anchors, row[0].y)
            regions.append(current)
            continue
        if current is not None:
            current.rows.append(row)
    return regions


def _header(row: list[_Fragment]) -> tuple[str, dict[str, float]] | None:
    kind = None
    anchors: dict[str, float] = {}
    for fragment in row:
        folded = _fold(fragment.text).strip(" .:")
        body = _BODY_LABELS.get(folded)
        if body is not None and "body" not in anchors:
            kind = body
            anchors["body"] = fragment.x
            continue
        role = _ROLE_LABELS.get(folded)
        if role is not None and role not in anchors:
            anchors[role] = fragment.x
    if kind is None or len(anchors) < 2:
        return None
    return kind, anchors


def _spans(regions: list[_Region]) -> list[tuple[float, float]]:
    spans: list[tuple[float, float]] = []
    for index, region in enumerate(regions):
        end = regions[index + 1].header_y if index + 1 < len(regions) else 10**9
        spans.append((region.header_y - 1, end - 0.5))
    return spans


def _covered(y: float, spans: list[tuple[float, float]]) -> bool:
    return any(start <= y < end for start, end in spans)


def _item_heading(text: str) -> str | None:
    """The line is exactly the word that introduces definitions or principles.

    ``3. Definitions`` is a contents entry, and a column label that shares its
    row with other cells is a table header, handled separately.
    """
    if "|" in text or len(text) > 40:
        return None
    cleaned = _CONTINUATION.sub("", text)
    token = _fold(cleaned).strip(" .:-")
    return _ITEM_HEADINGS.get(token)


def _stands_alone(fragment: _Fragment, fragments: list[_Fragment]) -> bool:
    return not any(
        other is not fragment and abs(other.y - fragment.y) <= 2
        for other in fragments
    )


def _rows(fragments: list[_Fragment]) -> list[list[_Fragment]]:
    ordered = sorted(fragments, key=lambda fragment: (fragment.y, fragment.x))
    rows: list[list[_Fragment]] = []
    for fragment in ordered:
        if rows and abs(fragment.y - rows[-1][0].y) <= 2:
            rows[-1].append(fragment)
            continue
        rows.append([fragment])
    return rows


def _fragments(page: pymupdf.Page, page_number: int) -> list[_Fragment]:
    fragments: list[_Fragment] = []
    for block in page.get_text("dict")["blocks"]:
        if block.get("type") != 0:
            continue
        for line in block["lines"]:
            spans = line["spans"]
            text = " ".join(
                "".join(span["text"] for span in spans).split()
            )
            if not text:
                continue
            y = float(line["bbox"][1])
            if y >= page.rect.height * 0.92:
                continue
            fragments.append(
                _Fragment(
                    text=text,
                    x=float(line["bbox"][0]),
                    y=y,
                    size=float(spans[0]["size"]),
                    page=page_number,
                )
            )
    return fragments


def _nearest(x: float, anchors: dict[str, float]) -> str | None:
    name, origin = min(anchors.items(), key=lambda item: abs(x - item[1]))
    if abs(x - origin) > 260:
        return None
    return name


def _text_floor(fragments: list[_Fragment]) -> float:
    if not fragments:
        return 0
    buckets: dict[float, int] = {}
    for fragment in fragments:
        key = round(fragment.size * 2) / 2
        buckets[key] = buckets.get(key, 0) + 1
    body = max(buckets, key=buckets.get)
    return body * 0.72


def _fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    without_marks = "".join(char for char in decomposed if not unicodedata.combining(char))
    return without_marks.casefold().strip()


def _finish(drafts: list[_Draft]) -> list[SourceItem]:
    items: list[SourceItem] = []
    for order, draft in enumerate(drafts, start=1):
        wording = " ".join(draft.wording).strip()
        reference = " ".join(draft.reference).strip()
        items.append(
            SourceItem(
                order=order,
                kind=draft.kind,  # type: ignore[arg-type]
                identifier=draft.identifier,
                concept=draft.concept,
                wording=wording,
                reference=reference or None,
                page=draft.page,
            )
        )
    return items
