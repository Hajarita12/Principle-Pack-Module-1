import base64

import pytest
from fastapi.testclient import TestClient

from app.library import LibraryError, list_packs, load_pack, load_source, save_pack
from app.main import app
from app.schemas import (
    DocumentInfo,
    EnrichedReading,
    FigureView,
    PackDraft,
    SourceItem,
    StructureNode,
    UnresolvedTarget,
)

client = TestClient(app)


def _draft(
    decisions: dict[str, str],
    *,
    wording: str = "Grades 1 to 5 are performing grades.",
    revised: dict[str, str] | None = None,
) -> PackDraft:
    return PackDraft(
        document=DocumentInfo(
            filename="note.pdf",
            title="Condition grading",
            standard_id="NCS-WMG-2024",
            issued_on="12 MARCH 2024",
            page_count=2,
        ),
        nodes=[
            StructureNode(
                order=1,
                kind="section",
                identifier="4",
                title="Definition of condition grades",
                start_page=1,
                end_page=2,
            )
        ],
        definitions=[
            SourceItem(
                order=1,
                kind="definition",
                identifier="3.6",
                concept="Segment",
                wording="A length of water main.",
                page=1,
            )
        ],
        principles=[
            SourceItem(order=1, kind="principle", identifier="4.2", wording=wording, page=1),
            SourceItem(
                order=2,
                kind="principle",
                identifier="4.3",
                wording="All segments use one scale.",
                reference="MW/GL/2019/04, §8",
                page=1,
            ),
        ],
        readings=[
            EnrichedReading(
                order=1,
                identifier="4.2",
                page=1,
                wording=wording,
                paragraph=wording,
                interpretation="Five performing grades, then F outside them.",
                figure=FigureView(image_base64="abc"),
            ),
            EnrichedReading(
                order=2,
                identifier="4.3",
                page=1,
                wording="All segments use one scale.",
                paragraph="All segments (A length of water main.) use one scale.",
                unresolved=[UnresolvedTarget(citation="MW/GL/2019/04, §8", kind="document")],
            ),
        ],
        decisions=decisions,
        revised=revised or {},
    )


def test_a_pack_is_saved_only_when_every_principle_is_accepted(tmp_path):
    with pytest.raises(LibraryError):
        save_pack(_draft({"1": "accepted"}), tmp_path)
    with pytest.raises(LibraryError):
        save_pack(_draft({"1": "accepted", "2": "returned"}), tmp_path)


def test_a_saved_pack_keeps_the_standard_and_the_accepted_reading(tmp_path):
    saved = save_pack(
        _draft({"1": "accepted", "2": "accepted"}, revised={"2": "All segments share one scale."}),
        tmp_path,
    )
    assert saved.document.standard_id == "NCS-WMG-2024"
    assert saved.document.issued_on == "12 MARCH 2024"
    assert [node.identifier for node in saved.nodes] == ["4"]
    assert saved.definitions[0].identifier == "3.6"
    assert saved.definitions[0].wording == "A length of water main."
    scale, segments = saved.principles
    assert scale.identifier == "4.2"
    assert scale.wording == "Grades 1 to 5 are performing grades."
    assert scale.enriched_reading == "Five performing grades, then F outside them."
    assert scale.figure is not None
    assert scale.figure.image_base64 == "abc"
    assert segments.identifier == "4.3"
    assert segments.enriched_reading == "All segments share one scale."
    assert [(item.citation, item.kind) for item in segments.unresolved] == [
        ("MW/GL/2019/04, §8", "document")
    ]
    assert load_pack(saved.id, tmp_path).principles[1].enriched_reading == segments.enriched_reading


def test_several_packs_can_be_stored_and_reopened(tmp_path):
    first = save_pack(_draft({"1": "accepted", "2": "accepted"}, wording="First scale."), tmp_path)
    second = save_pack(_draft({"1": "accepted", "2": "accepted"}, wording="Second scale."), tmp_path)
    listed = list_packs(tmp_path)
    assert {item.id for item in listed} == {first.id, second.id}
    assert load_pack(first.id, tmp_path).principles[0].wording == "First scale."
    assert load_pack(second.id, tmp_path).principles[0].wording == "Second scale."
    with pytest.raises(LibraryError):
        load_pack("../note", tmp_path)


def test_the_api_saves_and_reopens_a_validated_pack(tmp_path, monkeypatch):
    monkeypatch.setenv("PRINCIPLE_PACK_LIBRARY", str(tmp_path))
    refused = client.post(
        "/api/library/packs",
        json=_draft({"1": "accepted"}).model_dump(mode="json"),
    )
    assert refused.status_code == 400
    stored = client.post(
        "/api/library/packs",
        json=_draft({"1": "accepted", "2": "accepted"}).model_dump(mode="json"),
    )
    assert stored.status_code == 200
    pack_id = stored.json()["id"]
    listed = client.get("/api/library/packs")
    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()] == [pack_id]
    opened = client.get(f"/api/library/packs/{pack_id}")
    assert opened.status_code == 200
    assert opened.json()["principles"][1]["unresolved"][0]["citation"] == "MW/GL/2019/04, §8"
    missing = client.get("/api/library/packs/not-a-pack")
    assert missing.status_code == 404


def test_the_source_document_is_stored_beside_the_pack_and_can_be_downloaded(tmp_path, monkeypatch):
    monkeypatch.setenv("PRINCIPLE_PACK_LIBRARY", str(tmp_path))
    payload = b"%PDF-1.4 source"
    draft = _draft({"1": "accepted", "2": "accepted"}).model_copy(
        update={"source_pdf_base64": base64.b64encode(payload).decode("ascii")}
    )
    stored = client.post("/api/library/packs", json=draft.model_dump(mode="json"))
    assert stored.status_code == 200
    body = stored.json()
    assert body["source_available"] is True
    pack_id = body["id"]
    raw = (tmp_path / f"{pack_id}.json").read_text(encoding="utf-8")
    assert "source_pdf_base64" not in raw
    assert payload.decode("ascii") not in raw
    opened = client.get(f"/api/library/packs/{pack_id}")
    assert opened.json()["source_available"] is True
    downloaded = client.get(f"/api/library/packs/{pack_id}/source")
    assert downloaded.status_code == 200
    assert downloaded.content == payload
    assert downloaded.headers["content-type"] == "application/pdf"
    assert 'filename="note.pdf"' in downloaded.headers["content-disposition"]
    saved = load_source(pack_id, tmp_path)
    assert saved == (payload, "note.pdf")


def test_a_pack_without_a_file_has_no_download(tmp_path):
    saved = save_pack(_draft({"1": "accepted", "2": "accepted"}), tmp_path)
    assert saved.source_available is False
    with pytest.raises(LibraryError):
        load_source(saved.id, tmp_path)
    with pytest.raises(LibraryError):
        save_pack(
            _draft({"1": "accepted", "2": "accepted"}).model_copy(update={"source_pdf_base64": "not-pdf"}),
            tmp_path,
        )
