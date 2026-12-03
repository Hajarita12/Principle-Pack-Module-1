"""The sidebar opens an evaluation screen instead of the deck upload."""

from pathlib import Path

import httpx
from streamlit.testing.v1 import AppTest

APP = Path(__file__).resolve().parents[1] / "ui" / "streamlit_app.py"


class _Response:
    def __init__(self, url: str):
        self.status_code = 200
        self.content = b""
        self.text = ""
        self._url = url

    def json(self):
        if self._url.endswith("/health"):
            return {"status": "ok"}
        if self._url.rstrip("/").endswith("/packs"):
            return [
                {
                    "id": "568ff273-9281-427a-9b0a-1e50754d1a79",
                    "saved_at": "2026-12-02T12:00:00+00:00",
                    "title": "Condition grading",
                    "standard_id": "NCS-WMG-2024",
                    "principle_count": 2,
                }
            ]
        return {}


def test_evaluation_hides_the_deck_upload(monkeypatch):
    monkeypatch.setattr(httpx, "get", lambda url, timeout=None: _Response(url))
    app = AppTest.from_file(str(APP))
    app.run(timeout=20)
    assert not app.exception
    assert any(button.label == "Evaluation" for button in app.button)
    app.button(key="open-evaluation").click().run(timeout=20)
    assert not app.exception
    assert len(app.file_uploader) == 1
    assert app.file_uploader[0].label == "Documents to evaluate"
    labels = [item.label for item in app.selectbox]
    assert "Saved pack" in labels


def test_each_principle_shows_respected_or_not_addressed(monkeypatch):
    monkeypatch.setattr(httpx, "get", lambda url, timeout=None: _Response(url))
    app = AppTest.from_file(str(APP))
    app.session_state["screen"] = "evaluation"
    app.session_state["evaluation_report"] = {
        "pack_id": "568ff273-9281-427a-9b0a-1e50754d1a79",
        "pack_title": "Condition grading",
        "standard_id": "NCS-WMG-2024",
        "documents": [
            {
                "filename": "note.docx",
                "findings": [
                    {
                        "order": 1,
                        "identifier": "4.1",
                        "wording": "Every segment receives one grade.",
                        "addressed": True,
                        "how": "The note maps each segment.",
                        "passage": "Each segment is mapped to one grade.",
                    },
                    {
                        "order": 2,
                        "identifier": "5.1",
                        "wording": "The sample is cut by zone.",
                        "addressed": False,
                        "how": None,
                        "passage": None,
                    },
                ],
            }
        ],
    }
    app.run(timeout=20)
    assert not app.exception
    text = "\n".join(item.value for item in app.markdown)
    assert ":green-badge[Respected]" in text
    assert ":orange-badge[Not addressed]" in text
    assert "The sample is cut by zone." in text
    assert any("Each segment is mapped to one grade." in item.value for item in app.text)
