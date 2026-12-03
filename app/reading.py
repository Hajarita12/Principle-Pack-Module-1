"""Build an enriched reading for every principle.

A sentence is added only when the principle's own wording names a defined
concept, another principle, a section or an appendix. The sentence is the one
printed at that source. A named target that the deck does not contain stays
unresolved, with no sentence standing in for it.
"""

from __future__ import annotations

import re
import unicodedata
from html import escape

import pymupdf

from app.schemas import (
    EnrichedReading,
    SourceItem,
    SourcedSentence,
    StructureNode,
    UnresolvedTarget,
)
from app.structure import _body_size, _fold, _page_lines

_PRINCIPLE = re.compile(
    r"\b(?:principles?|principes?)\s+"
    r"(\d+(?:\.\d+)*(?:\s*\([^)]+\))?|[A-Za-z]+\d+)(?!\w)",
    re.IGNORECASE,
)
_SECTION = re.compile(
    r"\b(?:sections?|chapitres?|chapters?|parts?|parties|articles?)\s+"
    r"(\d+(?:\.\d+)*)(?!\.\d)",
    re.IGNORECASE,
)
_APPENDIX = re.compile(
    r"\b(?:appendices|appendix|annexes|annexe|annex)\s+"
    r"([A-Za-z]\d+|\d+(?:\.\d+)*|[A-Za-z])\b",
    re.IGNORECASE,
)
_STRUCTURAL_LINE = re.compile(
    r"^(?:section|chapitre|chapter|part(?:ie)?|article|appendix|annexe|annex)\b",
    re.IGNORECASE,
)
_LEADING_SEE = re.compile(r"^(?:see|voir|cf\.?)\s+", re.IGNORECASE)
_BARE_ID = re.compile(r"^[A-Za-z]*\d+(?:\.\d+)*(?:\s*\([^)]+\))?$")


class _Hit:
    def __init__(self, start: int, end: int, kind: str, key: str, citation: str) -> None:
        self.start = start
        self.end = end
        self.kind = kind
        self.key = key
        self.citation = citation


def enrich_readings(
    pdf_bytes: bytes,
    nodes: list[StructureNode],
    definitions: list[SourceItem],
    principles: list[SourceItem],
    standard_id: str | None = None,
) -> list[EnrichedReading]:
    """Return one enriched reading per principle, in deck order."""
    if not principles:
        return []
    try:
        document = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    except Exception as exc:
        raise ValueError("The file is not a readable PDF.") from exc

    try:
        sentences = _node_sentences(document, nodes)
    finally:
        document.close()

    principles_by_id: dict[str, list[SourceItem]] = {}
    for item in principles:
        principles_by_id.setdefault(_norm_id(item.identifier), []).append(item)
    nodes_by_id = {(_norm_id(node.identifier), node.kind): node for node in nodes if node.identifier}
    concepts = _concepts(definitions)

    readings: list[EnrichedReading] = []
    for principle in principles:
        found, missing = _resolve(
            principle,
            concepts,
            principles_by_id,
            nodes_by_id,
            sentences,
            standard_id,
        )
        readings.append(
            EnrichedReading(
                order=principle.order,
                identifier=principle.identifier,
                page=principle.page,
                wording=principle.wording,
                paragraph=_paragraph(principle.wording, found, missing),
                sentences=found,
                unresolved=missing,
            )
        )
    return readings


def _paragraph(
    wording: str,
    sentences: list[SourcedSentence],
    unresolved: list[UnresolvedTarget],
) -> str:
    """The printed wording, with each explanation in parentheses after its word."""
    additions: list[tuple[int, int, str]] = []
    for index, sentence in enumerate(sentences):
        additions.append(
            (_insert_at(wording, sentence.citation), index, _parenthetical(sentence.sentence))
        )
    for index, target in enumerate(unresolved):
        note = f'Unresolved: "{target.citation}" is not in the deck.'
        additions.append(
            (_insert_at(wording, target.citation), len(sentences) + index, _parenthetical(note))
        )
    additions.sort(key=lambda item: (item[0], item[1]))
    text = wording
    shift = 0
    for end, _, addition in additions:
        piece = " " + addition
        at = end + shift
        text = text[:at] + piece + text[at:]
        shift += len(piece)
    return " ".join(text.split())


def _parenthetical(text: str) -> str:
    return "(" + " ".join(text.split()) + ")"


def _insert_at(wording: str, citation: str) -> int:
    """End of the cited words, so the principle sentence continues after the parenthesis."""
    span = _find_span(wording, citation, [])
    if span is None:
        return len(wording)
    return span[1]


_HIGHLIGHTS = (
    "#fde68a",
    "#bfdbfe",
    "#bbf7d0",
    "#ddd6fe",
    "#fed7aa",
    "#a5f3fc",
    "#fbcfe8",
    "#fcd34d",
)
_UNRESOLVED_COLOR = "#fecaca"


def highlight_reading(wording: str, sentences: list, unresolved: list) -> str:
    """Color each added sentence and the word it explains with the same color."""
    taken: list[tuple[int, int]] = []
    marks: list[tuple[tuple[int, int] | None, int, str, str, str]] = []
    for index, sentence in enumerate(sentences):
        citation = str(_value(sentence, "citation") or "")
        span = _find_span(wording, citation, taken)
        color = _HIGHLIGHTS[index % len(_HIGHLIGHTS)]
        label = _explain_label(sentence)
        text = _parenthetical(str(_value(sentence, "sentence") or ""))
        if span:
            taken.append(span)
            at = span[1]
        else:
            at = len(wording)
        marks.append((span, at, text, color, label))
    for target in unresolved:
        citation = str(_value(target, "citation") or "")
        span = _find_span(wording, citation, taken)
        label = f'"{citation}" is not in the deck'
        text = _parenthetical(f"Unresolved: {label}.")
        if span:
            taken.append(span)
            at = span[1]
        else:
            at = len(wording)
        marks.append((span, at, text, _UNRESOLVED_COLOR, label))

    opens: dict[int, tuple[int, str, str]] = {}
    inserts: dict[int, list[tuple[str, str, str]]] = {}
    for span, at, text, color, label in marks:
        if span is not None:
            opens[span[0]] = (span[1], color, label)
        inserts.setdefault(at, []).append((text, color, label))

    parts = ['<p style="line-height:1.7;margin:0">']
    index = 0
    length = len(wording)
    while index <= length:
        for text, color, label in inserts.get(index, []):
            parts.append(" ")
            parts.append(_mark(text, color, label, False))
        if index == length:
            break
        if index in opens:
            end, color, label = opens[index]
            parts.append(_mark(wording[index:end], color, label, True))
            index = end
            continue
        following = [pos for pos in list(opens) + list(inserts) if pos > index]
        nxt = min(following) if following else length
        parts.append(escape(wording[index:nxt]))
        index = nxt
    parts.append("</p>")
    return "".join(parts)


def _value(item: object, name: str):
    if isinstance(item, dict):
        return item.get(name)
    return getattr(item, name)


def _explain_label(sentence: object) -> str:
    kind = str(_value(sentence, "kind") or "").replace("_", " ").capitalize()
    identifier = str(_value(sentence, "identifier") or "")
    title = str(_value(sentence, "title") or "")
    page = _value(sentence, "page")
    bits = [bit for bit in (kind, identifier, title if title != identifier else "") if bit]
    if page:
        bits.append(f"page {page}")
    return "Explains " + " · ".join(bits)


def _find_span(
    wording: str,
    citation: str,
    taken: list[tuple[int, int]],
) -> tuple[int, int] | None:
    needle = _fold(citation)
    if not needle:
        return None
    folded, indexes = _folded_map(wording)
    start = 0
    while True:
        at = folded.find(needle, start)
        if at < 0:
            return None
        begin = indexes[at]
        end = indexes[at + len(needle) - 1] + 1
        if not any(begin < stop and end > open_ for open_, stop in taken):
            return begin, end
        start = at + 1


def _mark(text: str, color: str, label: str, strong: bool) -> str:
    weight = "font-weight:600;" if strong else ""
    return (
        f'<span title="{escape(label)}" '
        f'style="background:{color};border-radius:3px;padding:1px 3px;{weight}">'
        f"{escape(text)}</span>"
    )


def _resolve(
    principle: SourceItem,
    concepts: list[tuple[str, SourceItem]],
    principles_by_id: dict[str, list[SourceItem]],
    nodes_by_id: dict[tuple[str, str], StructureNode],
    sentences: dict[tuple[str, str], tuple[str, int]],
    standard_id: str | None,
) -> tuple[list[SourcedSentence], list[UnresolvedTarget]]:
    hits = _hits(principle.wording, concepts)
    reference_hits, document = _reference_hits(principle.reference, standard_id)
    found: list[SourcedSentence] = []
    missing: list[UnresolvedTarget] = []
    seen_found: set[tuple[str, str, int]] = set()
    seen_missing: set[str] = set()

    for hit in hits + reference_hits:
        if hit.kind == "principle":
            _add_principles(
                hit, principle, principles_by_id, found, missing, seen_found, seen_missing
            )
            continue
        if hit.kind == "section":
            _add_node(
                hit,
                ("subsection", "section"),
                nodes_by_id,
                sentences,
                found,
                missing,
                seen_found,
                seen_missing,
            )
            continue
        if hit.kind == "appendix":
            _add_node(
                hit,
                ("appendix",),
                nodes_by_id,
                sentences,
                found,
                missing,
                seen_found,
                seen_missing,
            )
            continue
        _add_concept(hit, concepts, found, seen_found)

    if document is not None and _fold(document) not in seen_missing:
        missing.append(UnresolvedTarget(citation=document, kind="document"))
    return found, missing


def _hits(wording: str, concepts: list[tuple[str, SourceItem]]) -> list[_Hit]:
    found: list[_Hit] = []
    for match in _PRINCIPLE.finditer(wording):
        found.append(_hit(match, "principle", _norm_id(match.group(1))))
    for match in _SECTION.finditer(wording):
        found.append(_hit(match, "section", _norm_id(match.group(1))))
    for match in _APPENDIX.finditer(wording):
        found.append(_hit(match, "appendix", _norm_id(match.group(1))))
    folded, indexes = _folded_map(wording)
    for phrase, _item in concepts:
        pattern = _phrase_pattern(phrase)
        for match in pattern.finditer(folded):
            start = indexes[match.start()]
            end = indexes[match.end() - 1] + 1
            found.append(
                _Hit(start, end, "concept", phrase, wording[start:end])
            )
    return _keep(found)


def _reference_hits(
    reference: str | None,
    standard_id: str | None,
) -> tuple[list[_Hit], str | None]:
    if not reference:
        return [], None
    hits: list[_Hit] = []
    for match in _PRINCIPLE.finditer(reference):
        hits.append(_hit(match, "principle", _norm_id(match.group(1))))
    for match in _SECTION.finditer(reference):
        hits.append(_hit(match, "section", _norm_id(match.group(1))))
    for match in _APPENDIX.finditer(reference):
        hits.append(_hit(match, "appendix", _norm_id(match.group(1))))
    hits = _keep(hits)
    leftover = _LEADING_SEE.sub("", _uncovered(reference, hits)).strip(" .,:;")
    if not leftover or _is_this_document(leftover, standard_id):
        return hits, None
    if not re.search(r"[A-Za-z0-9]", leftover):
        return hits, None
    return hits, " ".join(leftover.split())


def _add_principles(
    hit: _Hit,
    current: SourceItem,
    principles_by_id: dict[str, list[SourceItem]],
    found: list[SourcedSentence],
    missing: list[UnresolvedTarget],
    seen_found: set[tuple[str, str, int]],
    seen_missing: set[str],
) -> None:
    listed = principles_by_id.get(hit.key, [])
    targets = [item for item in listed if item.order != current.order]
    if not listed:
        _mark_missing(hit.citation, "principle", missing, seen_missing)
        return
    if not targets:
        return
    for item in targets:
        sentence = _first_sentence(item.wording)
        _mark_found(
            SourcedSentence(
                citation=hit.citation,
                kind="principle",
                identifier=item.identifier,
                title=item.concept or item.identifier,
                page=item.page,
                sentence=sentence,
            ),
            found,
            seen_found,
        )


def _add_node(
    hit: _Hit,
    kinds: tuple[str, ...],
    nodes_by_id: dict[tuple[str, str], StructureNode],
    sentences: dict[tuple[str, str], tuple[str, int]],
    found: list[SourcedSentence],
    missing: list[UnresolvedTarget],
    seen_found: set[tuple[str, str, int]],
    seen_missing: set[str],
) -> None:
    node = None
    for kind in kinds:
        node = nodes_by_id.get((hit.key, kind))
        if node is not None:
            break
    if node is None:
        _mark_missing(hit.citation, hit.kind, missing, seen_missing)
        return
    sentence, page = sentences.get((node.kind, _norm_id(node.identifier or "")), (node.title, node.start_page))
    _mark_found(
        SourcedSentence(
            citation=hit.citation,
            kind=node.kind,  # type: ignore[arg-type]
            identifier=node.identifier,
            title=node.title,
            page=page,
            sentence=sentence,
        ),
        found,
        seen_found,
    )


def _add_concept(
    hit: _Hit,
    concepts: list[tuple[str, SourceItem]],
    found: list[SourcedSentence],
    seen_found: set[tuple[str, str, int]],
) -> None:
    for phrase, item in concepts:
        if phrase != hit.key:
            continue
        _mark_found(
            SourcedSentence(
                citation=hit.citation,
                kind="definition",
                identifier=item.identifier,
                title=item.concept or item.identifier,
                page=item.page,
                sentence=_first_sentence(item.wording),
            ),
            found,
            seen_found,
        )


def _mark_found(
    sentence: SourcedSentence,
    found: list[SourcedSentence],
    seen: set[tuple[str, str, int]],
) -> None:
    key = (sentence.kind, _norm_id(sentence.identifier or sentence.title), sentence.page)
    if key in seen:
        return
    seen.add(key)
    found.append(sentence)


def _mark_missing(
    citation: str,
    kind: str,
    missing: list[UnresolvedTarget],
    seen: set[str],
) -> None:
    key = _fold(citation)
    if key in seen:
        return
    seen.add(key)
    missing.append(UnresolvedTarget(citation=citation.strip(), kind=kind))  # type: ignore[arg-type]


def _concepts(definitions: list[SourceItem]) -> list[tuple[str, SourceItem]]:
    named: list[tuple[str, SourceItem]] = []
    for item in definitions:
        label = (item.concept or "").strip()
        if not label or _BARE_ID.match(label):
            continue
        named.append((_fold(label), item))
    named.sort(key=lambda pair: len(pair[0]), reverse=True)
    return named


def _node_sentences(
    document: pymupdf.Document,
    nodes: list[StructureNode],
) -> dict[tuple[str, str], tuple[str, int]]:
    cached: dict[tuple[str, str], tuple[str, int]] = {}
    for node in nodes:
        if node.kind not in {"section", "subsection", "appendix"} or not node.identifier:
            continue
        cached[(node.kind, _norm_id(node.identifier))] = _opening_sentence(document, node)
    return cached


def _opening_sentence(document: pymupdf.Document, node: StructureNode) -> tuple[str, int]:
    located = []
    body_by_page: dict[int, float] = {}
    for number in range(node.start_page, node.end_page + 1):
        page = document[number - 1]
        lines = _in_reading_order(_page_lines(page))
        body_by_page[number] = _body_size(lines)
        for line in lines:
            located.append((number, page.rect.height, line))
    intro = next((index for index, item in enumerate(located) if _introduces(item[2].text, node)), None)
    pool = located[intro + 1 :] if intro is not None else located
    collected: list[str] = []
    page_number = node.start_page
    for number, height, line in pool:
        page_number = number
        if line.y < height * 0.08 or line.size > body_by_page[number] * 1.6:
            continue
        if _STRUCTURAL_LINE.match(line.text) and len(line.text) < 90:
            if collected:
                return _first_sentence(" ".join(collected)), page_number
            continue
        if _fold(line.text) == _fold(node.title) or not any(char.islower() for char in line.text):
            continue
        if len(line.text) < 20 and not collected:
            continue
        collected.append(line.text)
        sentence = _first_sentence(" ".join(collected))
        if sentence.endswith((".", "!", "?")) and len(sentence) >= 20:
            return sentence, number
    if collected:
        return _first_sentence(" ".join(collected)), page_number
    return node.title, node.start_page


def _introduces(text: str, node: StructureNode) -> bool:
    identifier = _norm_id(node.identifier or "")
    if node.kind == "appendix":
        match = _APPENDIX.search(text)
        return match is not None and _norm_id(match.group(1)) == identifier
    match = _SECTION.search(text)
    if match is not None and _norm_id(match.group(1)) == identifier:
        return True
    numbered = re.match(r"^(\d+(?:\.\d+)*)(?:[.)]|\s+\S)", text.strip())
    if numbered is None or _norm_id(numbered.group(1)) != identifier or len(text) > 90:
        return False
    rest = text.strip()[numbered.end() :].strip(" .)|")
    return not rest or not rest[0].islower()


def _hit(match: re.Match[str], kind: str, key: str) -> _Hit:
    return _Hit(match.start(), match.end(), kind, key, match.group(0).strip())


def _keep(hits: list[_Hit]) -> list[_Hit]:
    ordered = sorted(hits, key=lambda hit: (hit.start, -(hit.end - hit.start)))
    kept: list[_Hit] = []
    cursor = -1
    for hit in ordered:
        if hit.start < cursor:
            continue
        kept.append(hit)
        cursor = hit.end
    return kept


def _uncovered(text: str, hits: list[_Hit]) -> str:
    pieces: list[str] = []
    cursor = 0
    for hit in hits:
        pieces.append(text[cursor:hit.start])
        cursor = max(cursor, hit.end)
    pieces.append(text[cursor:])
    return " ".join("".join(pieces).split())


def _is_this_document(text: str, standard_id: str | None) -> bool:
    token = _fold(text).strip(" .,:;")
    if not token or not standard_id:
        return False
    standard = _fold(standard_id)
    if token == standard:
        return True
    return token == standard.split("-", 1)[0]


def _in_reading_order(lines: list) -> list:
    """Read each column from top to bottom, left column first.

    A line's place is its column, not the raw mix of vertical positions.
    An indent stays in the same column. A wide gap starts the next one.
    """
    if len(lines) < 2:
        return list(lines)
    ordered = sorted(lines, key=lambda line: line.x)
    groups = [[ordered[0]]]
    for line in ordered[1:]:
        anchor = min(item.x for item in groups[-1])
        if line.x - anchor > 100:
            groups.append([line])
        else:
            groups[-1].append(line)
    groups.sort(key=lambda group: min(item.x for item in group))
    sequenced = []
    for group in groups:
        group.sort(key=lambda line: (line.y, line.x))
        sequenced.extend(group)
    return sequenced


def _first_sentence(text: str) -> str:
    compact = " ".join(text.split())
    if not compact:
        return ""
    for match in re.finditer(r".+?(?<!\d)[.!?](?=\s|$)", compact):
        sentence = match.group(0).strip()
        if len(sentence) >= 20:
            return sentence
    return compact


def _phrase_pattern(phrase: str) -> re.Pattern[str]:
    words = phrase.split()
    body = r"\s+".join(re.escape(word) for word in words)
    if words and not words[-1].endswith("s"):
        body += r"s?"
    return re.compile(rf"(?<!\w){body}(?!\w)")


def _norm_id(value: str) -> str:
    compact = re.sub(r"\s+", " ", value).strip().casefold()
    compact = re.sub(r"\s*\(\s*", " (", compact)
    return compact.replace(" )", ")")


def _folded_map(text: str) -> tuple[str, list[int]]:
    folded: list[str] = []
    indexes: list[int] = []
    for index, char in enumerate(text):
        for piece in unicodedata.normalize("NFKD", char):
            if unicodedata.combining(piece):
                continue
            folded.append(piece.casefold())
            indexes.append(index)
    return "".join(folded), indexes
