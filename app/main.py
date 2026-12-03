import httpx
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import Response

from app.evaluate import EvaluationError, evaluate_pack
from app.figures import attach_figures
from app.items import extract_items
from app.interpret import interpret_figure_readings
from app.library import LibraryError, content_disposition, list_packs, load_pack, load_source, save_pack
from app.reading import enrich_readings
from app.revise import RevisionError, revise_reading
from app.schemas import (
    DeckStructure,
    EvaluationReport,
    PackDraft,
    PackSummary,
    RevisionRequest,
    RevisionResult,
    SavedPack,
)
from app.structure import extract_structure

app = FastAPI(
    title="Principle Pack",
    summary="Read a practice-rules deck and expose its structure, definitions, principles and enriched readings.",
    version="0.1.0",
)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/api/readings/revise", response_model=RevisionResult)
def revise_enriched_reading(body: RevisionRequest) -> RevisionResult:
    """Rewrite one enriched reading from the reviewer's note."""
    text = body.text.strip()
    note = body.note.strip()
    if not text or not note:
        raise HTTPException(status_code=400, detail="The reading and the note are required.")
    try:
        revised = revise_reading(text, note)
    except RevisionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 429:
            raise HTTPException(
                status_code=503,
                detail="The free model is temporarily rate-limited. Try again in a moment.",
            ) from exc
        raise HTTPException(
            status_code=502,
            detail=f"The model responded {exc.response.status_code}.",
        ) from exc
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail="The model did not respond.") from exc
    return RevisionResult(text=revised)


@app.get("/api/library/packs", response_model=list[PackSummary])
def read_library() -> list[PackSummary]:
    """List the validated packs that can be reopened."""
    return list_packs()


@app.get("/api/library/packs/{pack_id}", response_model=SavedPack)
def open_saved_pack(pack_id: str) -> SavedPack:
    """Reopen one validated pack."""
    try:
        return load_pack(pack_id)
    except LibraryError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/api/library/packs/{pack_id}/source")
def download_saved_source(pack_id: str) -> Response:
    """Return the source standard that was stored with a validated pack."""
    try:
        payload, filename = load_source(pack_id)
    except LibraryError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return Response(
        content=payload,
        media_type="application/pdf",
        headers={"Content-Disposition": content_disposition(filename)},
    )


@app.post("/api/library/packs/{pack_id}/evaluations", response_model=EvaluationReport)
async def evaluate_saved_pack(
    pack_id: str,
    files: list[UploadFile] = File(...),
) -> EvaluationReport:
    """Judge other documents against the principles stored in one saved pack."""
    try:
        pack = load_pack(pack_id)
    except LibraryError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    try:
        source, _filename = load_source(pack_id)
    except LibraryError:
        source = None
    documents = [(file.filename or "document", await file.read()) for file in files]
    try:
        return evaluate_pack(pack, documents, source=source)
    except EvaluationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 429:
            raise HTTPException(
                status_code=503,
                detail="The free model is temporarily rate-limited. Try again in a moment.",
            ) from exc
        raise HTTPException(
            status_code=502,
            detail=f"The model responded {exc.response.status_code}.",
        ) from exc
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail="The model did not respond.") from exc


@app.post("/api/library/packs", response_model=SavedPack)
def store_validated_pack(body: PackDraft) -> SavedPack:
    """Save a pack once every principle has been accepted."""
    try:
        return save_pack(body)
    except LibraryError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/decks/structure", response_model=DeckStructure)
async def read_deck_structure(file: UploadFile = File(...)) -> DeckStructure:
    """Receive a slide deck and return its structure, items and enriched readings."""
    filename = file.filename or "deck.pdf"
    if not filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="The file must be a PDF.")
    payload = await file.read()
    try:
        structure = extract_structure(payload, filename=filename)
        definitions, principles = extract_items(payload)
        figures = attach_figures(payload, principles)
        readings = enrich_readings(
            payload,
            structure.nodes,
            definitions,
            principles,
            structure.document.standard_id,
        )
        readings = interpret_figure_readings(readings, figures)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return structure.model_copy(
        update={"definitions": definitions, "principles": principles, "readings": readings}
    )
