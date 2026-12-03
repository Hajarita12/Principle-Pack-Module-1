"""Keep a principle whose body is a figure available as that figure.

A figure is a cluster of filled shapes, or one embedded image, sitting in the
principle's own row. Table rules, page bands and the sentence underneath are
not the figure. The wording that remains is the sentence beside the figure.
"""

from __future__ import annotations

import base64
import re
from dataclasses import dataclass

import pymupdf

from app.schemas import FigureView, SourceItem

_SENTENCE = re.compile(r"[.!?]")


@dataclass(frozen=True)
class _Line:
    text: str
    bbox: pymupdf.Rect


@dataclass
class PreparedFigure:
    png: bytes
    view: FigureView


def attach_figures(pdf_bytes: bytes, principles: list[SourceItem]) -> dict[int, PreparedFigure]:
    """Attach each figure-body to its principle and drop the figure's labels from the wording."""
    if not principles or not pdf_bytes:
        return {}
    try:
        document = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    except Exception as exc:
        raise ValueError("The file is not a readable PDF.") from exc

    found: dict[int, PreparedFigure] = {}
    try:
        by_page: dict[int, list[SourceItem]] = {}
        for principle in principles:
            by_page.setdefault(principle.page, []).append(principle)
        for page_number, group in by_page.items():
            if page_number < 1 or page_number > document.page_count:
                continue
            page = document[page_number - 1]
            lines = _lines(page)
            bands = _bands(lines, group, page.rect.height)
            for principle, band, identifier_x in bands:
                prepared = _figure_for(page, lines, band)
                if prepared is None:
                    continue
                cleaned = _wording_outside(
                    lines, band, prepared.clip, page.rect.width, identifier_x, principle.identifier
                )
                if cleaned:
                    principle.wording = cleaned
                found[principle.order] = prepared.figure
    finally:
        document.close()
    return found


@dataclass
class _ClipFigure:
    clip: pymupdf.Rect
    figure: PreparedFigure


def _figure_for(page: pymupdf.Page, lines: list[_Line], band: tuple[float, float]) -> _ClipFigure | None:
    parts = _parts(page, band)
    if len(parts) < 2 and not any(part.image for part in parts):
        return None
    union = pymupdf.Rect(parts[0].rect)
    for part in parts[1:]:
        union |= part.rect
    clip = pymupdf.Rect(union)
    for line in lines:
        if line.bbox.y1 < band[0] or line.bbox.y0 > band[1]:
            continue
        if not _is_label(line.text):
            continue
        gap = _gap(line.bbox, union)
        if gap > 24:
            continue
        clip |= line.bbox
    clip.x0 -= 3
    clip.y0 -= 3
    clip.x1 += 3
    clip.y1 += 3
    for line in lines:
        if not _is_prose(line.text):
            continue
        if clip.intersects(line.bbox) and line.bbox.y0 >= union.y0:
            clip.y1 = min(clip.y1, line.bbox.y0 - 1)
    clip &= page.rect
    if clip.is_empty or clip.width < 12 or clip.height < 12:
        return None
    pixmap = page.get_pixmap(matrix=pymupdf.Matrix(2, 2), clip=clip, alpha=False)
    png = pixmap.tobytes("png")
    encoded = base64.b64encode(png).decode("ascii")
    return _ClipFigure(clip, PreparedFigure(png, FigureView(image_base64=encoded)))


@dataclass(frozen=True)
class _Part:
    rect: pymupdf.Rect
    image: bool


def _parts(page: pymupdf.Page, band: tuple[float, float]) -> list[_Part]:
    parts: list[_Part] = []
    limit = page.rect.width * 0.45
    for drawing in page.get_drawings():
        if not drawing.get("fill"):
            continue
        rects = [
            pymupdf.Rect(item[1])
            for item in drawing.get("items") or []
            if item and item[0] == "re"
        ]
        if not rects:
            rects = [pymupdf.Rect(drawing["rect"])]
        for rect in rects:
            if rect.y1 < band[0] or rect.y0 > band[1]:
                continue
            if rect.width < 16 or rect.height < 16 or rect.width > limit:
                continue
            parts.append(_Part(rect, False))
    for info in page.get_image_info():
        rect = pymupdf.Rect(info.get("bbox") or info.get("rect") or (0, 0, 0, 0))
        if rect.y1 < band[0] or rect.y0 > band[1]:
            continue
        if rect.width < 40 or rect.height < 40 or rect.width > page.rect.width * 0.7:
            continue
        parts.append(_Part(rect, True))
    return parts


def _bands(
    lines: list[_Line],
    principles: list[SourceItem],
    page_height: float,
) -> list[tuple[SourceItem, tuple[float, float], float]]:
    used: set[int] = set()
    located: list[tuple[SourceItem, float, float]] = []
    for principle in principles:
        for index, line in enumerate(lines):
            if index in used:
                continue
            if line.text == principle.identifier:
                used.add(index)
                located.append((principle, line.bbox.y0, line.bbox.x0))
                break
    located.sort(key=lambda item: item[1])
    floor = page_height * 0.92
    bands: list[tuple[SourceItem, tuple[float, float], float]] = []
    for index, (principle, top, identifier_x) in enumerate(located):
        bottom = located[index + 1][1] - 1 if index + 1 < len(located) else floor
        bands.append((principle, (top - 2, bottom), identifier_x))
    return bands


def _wording_outside(
    lines: list[_Line],
    band: tuple[float, float],
    clip: pymupdf.Rect,
    page_width: float,
    identifier_x: float,
    identifier: str,
) -> str:
    kept: list[str] = []
    for line in lines:
        if line.text == identifier or line.bbox.x0 < identifier_x + 12:
            continue
        if line.bbox.y0 < band[0] or line.bbox.y0 >= band[1]:
            continue
        if line.bbox.x0 > page_width * 0.75:
            continue
        center = pymupdf.Point((line.bbox.x0 + line.bbox.x1) / 2, (line.bbox.y0 + line.bbox.y1) / 2)
        if clip.contains(center):
            continue
        if _is_label(line.text) and _gap(line.bbox, clip) <= 8:
            continue
        kept.append(line.text)
    return " ".join(kept).strip()


def _lines(page: pymupdf.Page) -> list[_Line]:
    lines: list[_Line] = []
    for block in page.get_text("dict")["blocks"]:
        if block.get("type") != 0:
            continue
        for line in block["lines"]:
            text = " ".join("".join(span["text"] for span in line["spans"]).split())
            if not text:
                continue
            bbox = pymupdf.Rect(line["bbox"])
            if bbox.y0 >= page.rect.height * 0.92:
                continue
            lines.append(_Line(text, bbox))
    lines.sort(key=lambda item: (item.bbox.y0, item.bbox.x0))
    return lines


def _is_label(text: str) -> bool:
    compact = " ".join(text.split())
    return bool(compact) and len(compact) <= 40 and _SENTENCE.search(compact) is None


def _is_prose(text: str) -> bool:
    compact = " ".join(text.split())
    return len(compact) > 40 and _SENTENCE.search(compact) is not None


def _gap(rect: pymupdf.Rect, other: pymupdf.Rect) -> float:
    if rect.intersects(other):
        return 0
    horizontal = 0.0
    if rect.x1 < other.x0:
        horizontal = other.x0 - rect.x1
    elif other.x1 < rect.x0:
        horizontal = rect.x0 - other.x1
    vertical = 0.0
    if rect.y1 < other.y0:
        vertical = other.y0 - rect.y1
    elif other.y1 < rect.y0:
        vertical = rect.y0 - other.y1
    return max(horizontal, vertical)
