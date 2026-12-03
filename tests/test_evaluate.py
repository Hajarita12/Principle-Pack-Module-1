import base64
import io
import json
import zipfile

import pymupdf
import pytest
from fastapi.testclient import TestClient

from app.documents import read_document
from app.evaluate import EvaluationError, evaluate_pack, locate_passage
from app.library import save_pack
from app.main import app
from app.revise import MODELS
from app.schemas import (
    DocumentInfo,
    EnrichedReading,
    PackDraft,
    SavedPack,
    SourceItem,
    StoredPrinciple,
)

client = TestClient(app)


def _pack() -> SavedPack:
    return SavedPack(
        id="568ff273-9281-427a-9b0a-1e50754d1a79",
        saved_at="2026-12-02T12:00:00+00:00",
        document=DocumentInfo(
            filename="standard.pdf",
            title="Condition grading",
            standard_id="NCS-WMG-2024",
            page_count=2,
        ),
        nodes=[],
        definitions=[],
        principles=[
            StoredPrinciple(
                order=1,
                identifier="4.2",
                wording="Grades 1 to 5 are performing grades.",
                page=1,
                enriched_reading="Five performing grades, then F outside them.",
            ),
            StoredPrinciple(
                order=2,
                identifier="4.3",
                wording="All segments use one scale.",
                page=1,
                enriched_reading="All segments share one scale.",
            ),
        ],
    )


def _answer(identifier: str, passage: str, how: str) -> dict:
    return {"identifier": identifier, "addressed": True, "passage": passage, "how": how}


def test_a_report_names_the_document_and_keeps_only_a_real_passage():
    document = "Zone North\nuses one condition grade scale for cast iron."
    seen: list[str] = []

    def ask(prompt: str) -> str:
        seen.append(prompt)
        return json.dumps(
            [
                _answer(
                    "4.2",
                    "This sentence was invented by the model.",
                    "The note invents a second scale.",
                ),
                _answer(
                    "4.3",
                    "Zone North uses one condition grade scale",
                    "The note keeps one scale for the zone.",
                ),
            ]
        )

    report = evaluate_pack(_pack(), [("method-note.txt", document.encode())], complete_fn=ask)
    assert report.pack_title == "Condition grading"
    assert report.standard_id == "NCS-WMG-2024"
    assert report.documents[0].filename == "method-note.txt"
    missed, kept = report.documents[0].findings
    assert missed.identifier == "4.2"
    assert missed.wording == "Grades 1 to 5 are performing grades."
    assert missed.addressed is False
    assert missed.passage is None
    assert missed.how is None
    assert kept.identifier == "4.3"
    assert kept.addressed is True
    assert kept.passage == "Zone North\nuses one condition grade scale"
    assert kept.how == "The note keeps one scale for the zone."
    assert "Five performing grades, then F outside them." in seen[0]
    assert "Do not add a rule" in seen[0]
    assert "super-vl" not in MODELS[0]
    assert all("super-vl" not in model for model in MODELS)


def test_a_missing_principle_is_reported_as_not_addressed():
    document = "The note says nothing about grades."

    report = evaluate_pack(
        _pack(),
        [("note.txt", document.encode())],
        complete_fn=lambda _prompt: json.dumps([_answer("4.3", document, "It quotes the note.")]),
    )
    findings = {item.identifier: item for item in report.documents[0].findings}
    assert findings["4.2"].addressed is False
    assert findings["4.2"].passage is None
    assert findings["4.3"].passage == document


def test_several_documents_are_evaluated_against_the_saved_pack():
    report = evaluate_pack(
        _pack(),
        [
            ("north.txt", b"Zone North uses one condition grade scale."),
            ("south.txt", b"South records the pipes."),
        ],
        complete_fn=lambda prompt: json.dumps(
            [_answer("4.3", "Zone North uses one condition grade scale", "One scale.")]
            if "Zone North" in prompt
            else []
        ),
    )
    assert [item.filename for item in report.documents] == ["north.txt", "south.txt"]
    assert report.documents[0].findings[1].addressed is True
    assert report.documents[1].findings[1].addressed is False


def test_the_standard_itself_is_not_evaluated():
    source = b"%PDF-1.4 the standard"

    def ask(_prompt: str) -> str:
        raise AssertionError("the standard must not be sent to the model")

    with pytest.raises(EvaluationError, match="standard itself"):
        evaluate_pack(_pack(), [("standard.pdf", source)], source=source, complete_fn=ask)


def test_locate_passage_returns_the_document_span():
    document = "Zone North\nuses one condition grade scale."
    assert locate_passage(document, "Zone North uses one condition grade scale.") == document
    assert locate_passage(document, "a passage that is not written here") is None


def test_pdf_and_word_documents_yield_their_text():
    pdf = pymupdf.open()
    page = pdf.new_page()
    page.insert_text((72, 72), "Zone North uses one condition grade scale.")
    payload = pdf.tobytes()
    pdf.close()
    assert "Zone North uses one condition grade scale." in read_document("note.pdf", payload)

    body = (
        "<w:document xmlns:w=\"http://schemas.openxmlformats.org/wordprocessingml/2006/main\">"
        "<w:body><w:p><w:r><w:t>Zone North uses one condition grade scale.</w:t></w:r></w:p></w:body>"
        "</w:document>"
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("word/document.xml", body)
    assert read_document("note.docx", buffer.getvalue()) == "Zone North uses one condition grade scale."


def test_the_api_evaluates_a_saved_pack_and_refuses_the_standard(tmp_path, monkeypatch):
    monkeypatch.setenv("PRINCIPLE_PACK_LIBRARY", str(tmp_path))
    source = b"%PDF-1.4 standard"
    saved = save_pack(
        PackDraft(
            document=DocumentInfo(filename="standard.pdf", title="Condition grading", page_count=1),
            nodes=[],
            principles=[
                SourceItem(
                    order=1,
                    kind="principle",
                    identifier="4.3",
                    wording="All segments use one scale.",
                    page=1,
                )
            ],
            readings=[
                EnrichedReading(
                    order=1,
                    identifier="4.3",
                    page=1,
                    wording="All segments use one scale.",
                    paragraph="All segments share one scale.",
                )
            ],
            decisions={"1": "accepted"},
            source_pdf_base64=base64.b64encode(source).decode("ascii"),
        ),
        tmp_path,
    )
    monkeypatch.setattr(
        "app.evaluate.complete",
        lambda prompt, api_key=None: json.dumps(
            [_answer("4.3", "Zone North uses one condition grade scale.", "One scale is kept.")]
        ),
    )
    refused = client.post(
        f"/api/library/packs/{saved.id}/evaluations",
        files=[("files", ("standard.pdf", source, "application/pdf"))],
    )
    assert refused.status_code == 400
    stored = client.post(
        f"/api/library/packs/{saved.id}/evaluations",
        files=[
            (
                "files",
                ("north.txt", b"Zone North uses one condition grade scale.", "text/plain"),
            )
        ],
    )
    assert stored.status_code == 200
    body = stored.json()
    assert body["pack_title"] == "Condition grading"
    finding = body["documents"][0]["findings"][0]
    assert finding["identifier"] == "4.3"
    assert finding["wording"] == "All segments use one scale."
    assert finding["passage"] == "Zone North uses one condition grade scale."
    missing = client.post(
        "/api/library/packs/not-a-pack/evaluations",
        files=[("files", ("north.txt", b"Zone North uses one scale.", "text/plain"))],
    )
    assert missing.status_code == 404


def test_a_rate_limited_evaluation_model_is_skipped(monkeypatch):
    called: list[str] = []

    class _Response:
        def __init__(self, status_code: int) -> None:
            self.status_code = status_code

        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return {"choices": [{"message": {"content": "[]"}}]}

    def fake_post(url, headers, json, timeout):
        called.append(json["model"])
        if json["model"] == MODELS[0]:
            return _Response(429)
        return _Response(200)

    monkeypatch.setattr("app.evaluate.httpx.post", fake_post)
    from app.evaluate import complete

    assert complete("Compare this document.", api_key="test-key") == "[]"
    assert called[:2] == [MODELS[0], MODELS[1]]
    assert "super-vl" not in called[1]
