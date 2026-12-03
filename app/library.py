"""Store validated packs and open them again.

A pack is saved only when every principle has been accepted. The file keeps the
source standard, the structure, every definition, and every principle with its
printed identifier, wording and accepted enriched reading. Unresolved citations
stay unresolved.
"""

from __future__ import annotations

import base64
import binascii
import json
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

from app.review import pack_is_validated
from app.schemas import (
    EnrichedReading,
    PackDraft,
    PackSummary,
    SavedPack,
    StoredPrinciple,
)


class LibraryError(ValueError):
    """The pack cannot be saved or it is not in the library."""


def library_dir() -> Path:
    raw = os.environ.get("PRINCIPLE_PACK_LIBRARY", "").strip()
    path = Path(raw) if raw else Path(__file__).resolve().parents[1] / "library"
    path.mkdir(parents=True, exist_ok=True)
    return path


def save_pack(draft: PackDraft, directory: Path | None = None) -> SavedPack:
    """Write one validated pack and return it."""
    orders = [item.order for item in draft.principles]
    decisions = {int(key): value for key, value in draft.decisions.items()}
    if not pack_is_validated(orders, decisions):
        raise LibraryError("A pack can be saved only when every principle has been accepted.")
    readings = {item.order: item for item in draft.readings}
    revised = {int(key): value for key, value in draft.revised.items()}
    principles = [
        _stored(item.order, item.identifier, item.wording, item.reference, item.page, readings.get(item.order), revised)
        for item in draft.principles
    ]
    saved = SavedPack(
        id=str(uuid.uuid4()),
        saved_at=datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        document=draft.document,
        nodes=draft.nodes,
        definitions=draft.definitions,
        principles=principles,
    )
    folder = directory or library_dir()
    folder.mkdir(parents=True, exist_ok=True)
    source = _decode_source(draft.source_pdf_base64)
    _path(folder, saved.id).write_text(
        saved.model_dump_json(indent=2, exclude={"source_available"}),
        encoding="utf-8",
    )
    if source is not None:
        _pdf_path(folder, saved.id).write_bytes(source)
    return _with_source(saved, folder)


def list_packs(directory: Path | None = None) -> list[PackSummary]:
    """Return every stored pack, newest first."""
    folder = directory or library_dir()
    folder.mkdir(parents=True, exist_ok=True)
    packs: list[SavedPack] = []
    for path in folder.glob("*.json"):
        try:
            packs.append(SavedPack.model_validate_json(path.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError, ValueError):
            continue
    packs.sort(key=lambda item: item.saved_at, reverse=True)
    return [
        PackSummary(
            id=item.id,
            saved_at=item.saved_at,
            title=item.document.title or item.document.filename,
            standard_id=item.document.standard_id,
            principle_count=len(item.principles),
        )
        for item in packs
    ]


def load_pack(pack_id: str, directory: Path | None = None) -> SavedPack:
    """Reopen one stored pack."""
    folder = directory or library_dir()
    path = _path(folder, pack_id)
    if path is None or not path.is_file():
        raise LibraryError("This pack is not in the library.")
    try:
        saved = SavedPack.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        raise LibraryError("This pack is not in the library.") from exc
    return _with_source(saved, folder)


def load_source(pack_id: str, directory: Path | None = None) -> tuple[bytes, str]:
    """Return the original standard and a download name."""
    folder = directory or library_dir()
    saved = load_pack(pack_id, folder)
    path = _pdf_path(folder, pack_id)
    if path is None or not path.is_file():
        raise LibraryError("This pack has no source document.")
    filename = Path(saved.document.filename).name or "standard.pdf"
    return path.read_bytes(), filename


def content_disposition(filename: str) -> str:
    """Build a download header that keeps the source file name."""
    cleaned = Path(filename).name.replace('"', "").replace("\r", "").replace("\n", "") or "standard.pdf"
    ascii_name = cleaned.encode("ascii", "ignore").decode() or "standard.pdf"
    return f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(cleaned)}"


def _stored(
    order: int,
    identifier: str,
    wording: str,
    reference: str | None,
    page: int,
    reading: EnrichedReading | None,
    revised: dict[int, str],
) -> StoredPrinciple:
    return StoredPrinciple(
        order=order,
        identifier=identifier,
        wording=wording,
        reference=reference,
        page=page,
        enriched_reading=_accepted_reading(order, wording, reading, revised),
        unresolved=list(reading.unresolved) if reading is not None else [],
        figure=reading.figure if reading is not None else None,
    )


def _accepted_reading(
    order: int,
    wording: str,
    reading: EnrichedReading | None,
    revised: dict[int, str],
) -> str:
    replacement = revised.get(order, "").strip()
    if replacement:
        return replacement
    if reading is None:
        return wording
    interpretation = (reading.interpretation or "").strip()
    if interpretation:
        return interpretation
    return reading.paragraph or wording


def _decode_source(encoded: str | None) -> bytes | None:
    if encoded is None or not encoded.strip():
        return None
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise LibraryError("The source document could not be read.") from exc
    return raw or None


def _with_source(saved: SavedPack, folder: Path) -> SavedPack:
    path = _pdf_path(folder, saved.id)
    return saved.model_copy(update={"source_available": path is not None and path.is_file()})


def _pdf_path(folder: Path, pack_id: str) -> Path | None:
    json_path = _path(folder, pack_id)
    if json_path is None:
        return None
    return json_path.with_suffix(".pdf")


def _path(folder: Path, pack_id: str) -> Path | None:
    try:
        parsed = uuid.UUID(pack_id)
    except ValueError:
        return None
    return folder / f"{parsed}.json"
