"""Evaluate documents other than the standard against one saved pack.

The principles applied are those stored in the pack. A quoted passage is kept
only when it is present in the document. Otherwise the principle is reported
as not addressed, with no passage.
"""

from __future__ import annotations

import json
from collections.abc import Callable

import httpx

from app.documents import DocumentTextError, read_document
from app.interpret import load_api_key
from app.revise import MODELS
from app.schemas import (
    DocumentEvaluation,
    EvaluationReport,
    PrincipleFinding,
    SavedPack,
    StoredPrinciple,
)

_URL = "https://openrouter.ai/api/v1/chat/completions"
_BATCH = 4
_DOCUMENT_LIMIT = 30_000
_FOLD = str.maketrans(
    {
        "\u201c": '"',
        "\u201d": '"',
        "\u2018": "'",
        "\u2019": "'",
        "\u2013": "-",
        "\u2014": "-",
        "\u00a0": " ",
    }
)


class EvaluationError(ValueError):
    """The documents cannot be evaluated against this pack."""


def evaluate_pack(
    pack: SavedPack,
    documents: list[tuple[str, bytes]],
    *,
    source: bytes | None = None,
    api_key: str | None = None,
    complete_fn: Callable[[str], str] | None = None,
) -> EvaluationReport:
    """Judge each document against every principle in the saved pack."""
    if not pack.principles:
        raise EvaluationError("This pack has no principles to apply.")
    if not documents:
        raise EvaluationError("Choose at least one document.")
    ask = complete_fn or (lambda prompt: complete(prompt, api_key))
    title = pack.document.title or pack.document.filename
    evaluated = [
        _one_document(pack.principles, filename, payload, source, ask)
        for filename, payload in documents
    ]
    return EvaluationReport(
        pack_id=pack.id,
        pack_title=title,
        standard_id=pack.document.standard_id,
        documents=evaluated,
    )


def locate_passage(document: str, quote: str) -> str | None:
    """Return the document's own span for a quote, or nothing if it is not there."""
    folded_quote = _fold(quote.strip().strip('"').strip("'").strip())
    if len(folded_quote) < 12:
        return None
    folded, origins = _folded_index(document)
    start = folded.find(folded_quote)
    if start < 0:
        return None
    opening = origins[start]
    closing = origins[start + len(folded_quote) - 1] + 1
    return document[opening:closing]


def complete(prompt: str, api_key: str | None = None) -> str:
    """Ask the next free text model that answers. Figure interpretation stays separate."""
    key = load_api_key() if api_key is None else api_key.strip()
    if not key:
        raise EvaluationError("OPENROUTER_API_KEY is not set.")
    response = None
    for model in MODELS:
        response = httpx.post(
            _URL,
            headers={
                "Authorization": f"Bearer {key}",
                "Content-Type": "application/json",
            },
            json={"model": model, "messages": [{"role": "user", "content": prompt}]},
            timeout=90,
        )
        if response.status_code == 429:
            continue
        break
    assert response is not None
    response.raise_for_status()
    try:
        content = response.json()["choices"][0]["message"]["content"]
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise EvaluationError("The model did not return a report.") from exc
    if isinstance(content, list):
        content = " ".join(
            part.get("text", "") for part in content if isinstance(part, dict)
        )
    text = str(content).strip()
    if not text:
        raise EvaluationError("The model returned an empty report.")
    return text


def _one_document(
    principles: list[StoredPrinciple],
    filename: str,
    payload: bytes,
    source: bytes | None,
    ask: Callable[[str], str],
) -> DocumentEvaluation:
    if source is not None and payload == source:
        raise EvaluationError("The standard itself is not evaluated. Choose another document.")
    try:
        text = read_document(filename, payload)
    except DocumentTextError as exc:
        raise EvaluationError(str(exc)) from exc
    answers: dict[str, dict] = {}
    excerpt = text if len(text) <= _DOCUMENT_LIMIT else text[:_DOCUMENT_LIMIT]
    for batch in _batches(principles, _BATCH):
        raw = ask(_prompt(batch, excerpt))
        for item in _parse_items(raw):
            identifier = str(item.get("identifier", "")).strip()
            if identifier:
                answers[identifier] = item
    return DocumentEvaluation(
        filename=_basename(filename),
        findings=[_finding(principle, text, answers.get(principle.identifier)) for principle in principles],
    )


def _finding(principle: StoredPrinciple, document: str, answer: dict | None) -> PrincipleFinding:
    passage = None
    how = None
    addressed = False
    if answer is not None and _as_bool(answer.get("addressed")):
        passage = locate_passage(document, str(answer.get("passage") or ""))
        if passage is not None:
            addressed = True
            how = " ".join(str(answer.get("how") or "").split()) or (
                "The document addresses this principle in the passage below."
            )
    return PrincipleFinding(
        order=principle.order,
        identifier=principle.identifier,
        wording=principle.wording,
        addressed=addressed,
        how=how if addressed else None,
        passage=passage if addressed else None,
    )


def _prompt(principles: list[StoredPrinciple], document: str) -> str:
    blocks = []
    for principle in principles:
        requirement = principle.enriched_reading.strip() or principle.wording
        blocks.append(
            f"identifier: {principle.identifier}\n"
            f"Wording: {principle.wording}\n"
            f"Accepted requirement: {requirement}"
        )
    listed = "\n\n".join(blocks)
    return (
        "Compare the document with each principle from a saved pack.\n"
        "If the document addresses the accepted requirement, copy one contiguous passage "
        "exactly as it appears and say in one sentence how that passage addresses it. "
        "Do not add a rule the passage does not state. Do not use an ellipsis.\n"
        "If the document does not address the principle, set addressed to false and leave passage empty.\n"
        "Return only a JSON array. One object per principle, with keys "
        "identifier, addressed, passage, how.\n\n"
        f"Principles:\n{listed}\n\n"
        f"Document:\n{document}"
    )


def _parse_items(raw: str) -> list[dict]:
    text = raw.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[-1]
        fence = text.rfind("```")
        if fence >= 0:
            text = text[:fence]
    start_list = text.find("[")
    end_list = text.rfind("]")
    try:
        if start_list >= 0 and end_list > start_list:
            parsed = json.loads(text[start_list : end_list + 1])
            if isinstance(parsed, list):
                return [item for item in parsed if isinstance(item, dict)]
        start = text.find("{")
        end = text.rfind("}")
        if start < 0 or end <= start:
            raise EvaluationError("The model did not return a report.")
        parsed = json.loads(text[start : end + 1])
    except json.JSONDecodeError as exc:
        raise EvaluationError("The model did not return a report.") from exc
    if isinstance(parsed, dict):
        for key in ("findings", "principles", "results"):
            items = parsed.get(key)
            if isinstance(items, list):
                return [item for item in items if isinstance(item, dict)]
        return [parsed]
    raise EvaluationError("The model did not return a report.")


def _batches(principles: list[StoredPrinciple], size: int) -> list[list[StoredPrinciple]]:
    return [principles[index : index + size] for index in range(0, len(principles), size)]


def _as_bool(value: object) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"true", "yes", "addressed"}
    return False


def _fold(text: str) -> str:
    return " ".join(text.translate(_FOLD).split())


def _folded_index(text: str) -> tuple[str, list[int]]:
    chars: list[str] = []
    origins: list[int] = []
    pending_space = False
    started = False
    for index, char in enumerate(text):
        mapped = char.translate(_FOLD)
        if mapped.isspace():
            if started:
                pending_space = True
            continue
        if pending_space:
            chars.append(" ")
            origins.append(index)
            pending_space = False
        chars.append(mapped)
        origins.append(index)
        started = True
    return "".join(chars), origins


def _basename(filename: str) -> str:
    name = filename.replace("\\", "/").rsplit("/", 1)[-1].strip()
    return name or "document"
