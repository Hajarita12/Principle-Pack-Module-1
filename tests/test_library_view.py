"""The library view shows the stored pack and hides the deck upload."""

from pathlib import Path

import httpx
from streamlit.testing.v1 import AppTest

APP = Path(__file__).resolve().parents[1] / "ui" / "streamlit_app.py"


class _Response:
    def __init__(self, url: str):
        self.status_code = 200
        self.content = b"%PDF-1.4 source"
        self.text = ""
        self._url = url

    def json(self):
        if self._url.endswith("/health"):
            return {"status": "ok"}
        if self._url.rstrip("/").endswith("/packs"):
            return []
        return {}


def _get(url, timeout=None):
    return _Response(url)


def _pack() -> dict:
    return {
        "id": "568ff273-9281-427a-9b0a-1e50754d1a79",
        "saved_at": "2026-12-02T12:00:00+00:00",
        "source_available": True,
        "document": {
            "filename": "note.pdf",
            "title": "Condition grading",
            "standard_id": "NCS-WMG-2024",
            "issued_on": "12 MARCH 2024",
            "page_count": 2,
        },
        "nodes": [
            {
                "order": 1,
                "kind": "section",
                "identifier": "4",
                "title": "Definition of condition grades",
                "start_page": 1,
                "end_page": 2,
                "parent_identifier": None,
            }
        ],
        "definitions": [
            {
                "order": 1,
                "kind": "definition",
                "identifier": "3.6",
                "concept": "Segment",
                "wording": "A length of water main.",
                "reference": None,
                "page": 1,
            }
        ],
        "principles": [
            {
                "order": 1,
                "identifier": "4.2",
                "wording": "Grades 1 to 5 are performing grades.",
                "reference": None,
                "page": 1,
                "enriched_reading": "Five performing grades, then F outside them.",
                "unresolved": [],
                "figure": None,
            }
        ],
    }


def test_an_opened_pack_offers_the_source_and_hides_the_upload(monkeypatch):
    monkeypatch.setattr(httpx, "get", _get)
    app = AppTest.from_file(str(APP))
    app.session_state["opened_pack"] = _pack()
    app.run()
    assert not app.exception
    assert len(app.file_uploader) == 0
    assert any("Download note.pdf" in button.label for button in app.download_button)
    text = "\n".join(item.value for item in (*app.subheader, *app.markdown))
    assert "Source" in text
    assert "Structure" in text
    assert "Definitions" in text
    assert "Principles" in text
    assert "4.2" in text
    assert "Grades 1 to 5 are performing grades." in text
    assert "Accepted enriched reading" in text
    assert "Five performing grades, then F outside them." in text
    assert "3.6" in text


def test_the_review_screen_still_offers_the_deck_upload(monkeypatch):
    monkeypatch.setattr(httpx, "get", _get)
    app = AppTest.from_file(str(APP))
    app.run()
    assert not app.exception
    assert len(app.file_uploader) == 1
    assert app.file_uploader[0].label == "Deck PDF"
