import pymupdf
import pytest
from fastapi.testclient import TestClient

from app.figures import attach_figures
from app.interpret import InterpretationError, interpret_figure, interpret_figure_readings
from app.items import extract_items
from app.main import app
from app.reading import enrich_readings
from app.schemas import EnrichedReading

client = TestClient(app)


def _deck() -> bytes:
    document = pymupdf.open()
    page = document.new_page(width=960, height=540)
    for x, label in ((50, "ID"), (110, "PRINCIPLES"), (800, "REFERENCE")):
        page.insert_text(pymupdf.Point(x, 80), label, fontsize=11, fontname="helv")
    page.insert_text(pymupdf.Point(50, 140), "2.1", fontsize=11, fontname="helv")
    page.insert_text(pymupdf.Point(110, 140), "Keep one written rule.", fontsize=11, fontname="helv")
    shape = page.new_shape()
    shape.draw_rect(pymupdf.Rect(40, 155, 920, 168))
    shape.finish(fill=(0.9, 0.9, 0.9))
    shape.commit()
    page.insert_text(pymupdf.Point(50, 210), "2.2", fontsize=11, fontname="helv")
    page.insert_text(pymupdf.Point(120, 236), "Low", fontsize=10, fontname="helv")
    shape = page.new_shape()
    for left in (120, 160, 200):
        shape.draw_rect(pymupdf.Rect(left, 248, left + 28, 278))
    shape.finish(color=(0.2, 0.2, 0.2), fill=(0.85, 0.9, 0.85), width=1)
    shape.commit()
    page.insert_text(
        pymupdf.Point(110, 320),
        "The scale names five bands.",
        fontsize=11,
        fontname="helv",
    )
    payload = document.tobytes()
    document.close()
    return payload


def test_a_principle_whose_body_is_a_figure_keeps_that_figure_and_its_wording():
    payload = _deck()
    _, principles = extract_items(payload)
    figures = attach_figures(payload, principles)
    by_id = {item.identifier: item for item in principles}
    assert "2.1" not in {item.identifier for item in principles if item.order in figures}
    figure = figures[by_id["2.2"].order]
    assert figure.view.media_type == "image/png"
    assert figure.png.startswith(b"\x89PNG")
    assert by_id["2.2"].wording == "The scale names five bands."
    assert "Low" not in by_id["2.2"].wording
    assert by_id["2.1"].wording == "Keep one written rule."


def test_a_figure_reading_is_the_interpretation_and_a_failure_stays_visible(monkeypatch):
    payload = _deck()
    _, principles = extract_items(payload)
    figures = attach_figures(payload, principles)
    readings = enrich_readings(payload, [], [], principles)

    def fail(wording: str, png: bytes) -> str:
        raise InterpretationError("OPENROUTER_API_KEY is not set.")

    monkeypatch.setattr("app.interpret.interpret_figure", fail)
    failed = interpret_figure_readings(readings, figures)
    scale = next(item for item in failed if item.identifier == "2.2")
    assert scale.figure is not None
    assert scale.interpretation == (
        "The figure could not be interpreted. OPENROUTER_API_KEY is not set."
    )
    plain = next(item for item in failed if item.identifier == "2.1")
    assert plain.figure is None
    assert plain.interpretation is None


def test_the_interpreter_sends_the_figure_to_the_free_vision_model(monkeypatch):
    captured: dict = {}

    class _Response:
        status_code = 200

        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return {"choices": [{"message": {"content": "Five bands sit on one scale."}}]}

    def fake_post(url, headers, json, timeout):
        captured["url"] = url
        captured["json"] = json
        captured["authorization"] = headers["Authorization"]
        return _Response()

    monkeypatch.setattr("app.interpret.httpx.post", fake_post)
    text = interpret_figure("The scale names five bands.", b"\x89PNG", api_key="test-key")
    assert text == "Five bands sit on one scale."
    assert captured["json"]["model"] == "nvidia/nemotron-3.5-super-vl:free"
    assert captured["authorization"] == "Bearer test-key"
    image = captured["json"]["messages"][0]["content"][1]
    assert image["type"] == "image_url"
    assert image["image_url"]["url"].startswith("data:image/png;base64,")


def test_a_missing_key_does_not_call_the_model():
    with pytest.raises(InterpretationError):
        interpret_figure("The scale names five bands.", b"\x89PNG", api_key="")


def test_the_api_returns_the_figure_and_its_interpretation(monkeypatch):
    monkeypatch.setattr(
        "app.interpret.interpret_figure",
        lambda wording, png: "The figure shows the five bands.",
    )
    response = client.post(
        "/api/decks/structure",
        files={"file": ("scale.pdf", _deck(), "application/pdf")},
    )
    assert response.status_code == 200
    body = response.json()
    readings = {item["identifier"]: item for item in body["readings"]}
    assert readings["2.1"]["figure"] is None
    assert readings["2.2"]["interpretation"] == "The figure shows the five bands."
    assert readings["2.2"]["figure"]["image_base64"]
    assert body["principles"][1]["wording"] == "The scale names five bands."


def test_readings_without_a_figure_leave_the_interpretation_empty():
    reading = EnrichedReading(
        order=1,
        identifier="2.1",
        page=1,
        wording="Keep one written rule.",
        paragraph="Keep one written rule.",
    )
    assert interpret_figure_readings([reading], {})[0].interpretation is None
