import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.review import ACCEPTED, RETURNED, pack_is_validated
from app.revise import RevisionError, revise_reading

client = TestClient(app)


def test_a_pack_is_validated_only_when_every_principle_is_accepted():
    assert pack_is_validated([], {}) is False
    assert pack_is_validated([1], {}) is False
    assert pack_is_validated([1], {1: RETURNED}) is False
    assert pack_is_validated([1, 2], {1: ACCEPTED}) is False
    assert pack_is_validated([1, 2], {1: ACCEPTED, 2: RETURNED}) is False
    assert pack_is_validated([1], {1: ACCEPTED}) is True
    assert pack_is_validated([1, 2], {1: ACCEPTED, 2: ACCEPTED}) is True


def test_a_note_revises_the_enriched_reading_with_the_text_model(monkeypatch):
    captured: dict = {}

    class _Response:
        status_code = 200

        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return {"choices": [{"message": {"content": "The grade follows the accepted scale."}}]}

    def fake_post(url, headers, json, timeout):
        captured["json"] = json
        captured["authorization"] = headers["Authorization"]
        return _Response()

    monkeypatch.setattr("app.revise.httpx.post", fake_post)
    text = revise_reading(
        "Grades 1 to 5 are performing grades.",
        "Say that grade F is outside those grades.",
        api_key="test-key",
    )
    assert text == "The grade follows the accepted scale."
    assert captured["json"]["model"] == "baidu/ernie-5.5-flash-preview:free"
    assert "super-vl" not in captured["json"]["model"]
    assert "Say that grade F is outside those grades." in captured["json"]["messages"][0]["content"]
    assert captured["authorization"] == "Bearer test-key"


def test_a_rate_limited_model_is_skipped_for_the_next_free_model(monkeypatch):
    called: list[str] = []

    class _Response:
        def __init__(self, status_code: int, content: str = "") -> None:
            self.status_code = status_code
            self._content = content

        def raise_for_status(self) -> None:
            if self.status_code >= 400:
                raise AssertionError("a later model should have answered")

        def json(self) -> dict:
            return {"choices": [{"message": {"content": self._content}}]}

    def fake_post(url, headers, json, timeout):
        called.append(json["model"])
        if json["model"] == "baidu/ernie-5.5-flash-preview:free":
            return _Response(429)
        return _Response(200, "Grade F stays outside the performing grades.")

    monkeypatch.setattr("app.revise.httpx.post", fake_post)
    text = revise_reading("Grades 1 to 5 are performing grades.", "Keep grade F outside.", api_key="test-key")
    assert text == "Grade F stays outside the performing grades."
    assert called[:2] == [
        "baidu/ernie-5.5-flash-preview:free",
        "nvidia/nemotron-3.5-lightning:free",
    ]


def test_a_missing_note_is_refused_before_the_model_is_called(monkeypatch):
    def fail(*args, **kwargs):
        raise AssertionError("the model must not be called")

    monkeypatch.setattr("app.revise.httpx.post", fail)
    response = client.post("/api/readings/revise", json={"text": "A reading.", "note": "  "})
    assert response.status_code == 400
    assert response.json()["detail"] == "The reading and the note are required."


def test_the_revise_endpoint_returns_the_rewritten_reading(monkeypatch):
    monkeypatch.setattr(
        "app.main.revise_reading",
        lambda text, note: "The revised reading.",
    )
    response = client.post(
        "/api/readings/revise",
        json={"text": "The old reading.", "note": "Make the scale explicit."},
    )
    assert response.status_code == 200
    assert response.json() == {"text": "The revised reading."}


def test_a_missing_key_stays_a_visible_error():
    with pytest.raises(RevisionError):
        revise_reading("The old reading.", "Make the scale explicit.", api_key="")
