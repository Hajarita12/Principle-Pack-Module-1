from pathlib import Path

import pymupdf
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.structure import extract_structure

SAMPLE = Path(__file__).resolve().parents[1] / "samples" / "condition-grading.pdf"
client = TestClient(app)


def _write(page: pymupdf.Page, y: float, text: str, size: float) -> None:
    page.insert_text(pymupdf.Point(72, y), text, fontsize=size, fontname="helv")


@pytest.fixture()
def synthetic_pdf() -> bytes:
    document = pymupdf.open()

    cover = document.new_page(width=960, height=540)
    _write(cover, 160, "PRACTICE RULES:", 40)
    _write(cover, 210, "CONDITION GRADING", 40)
    _write(cover, 470, "12 MARCH 2024", 16)
    _write(cover, 80, "NCS-WMG-2024", 14)

    opener = document.new_page(width=960, height=540)
    _write(opener, 200, "1", 80)
    _write(opener, 280, "Section 1.", 30)
    _write(opener, 330, "Scope of the rules", 26)

    body = document.new_page(width=960, height=540)
    _write(body, 40, "1 | Scope of the rules", 17)
    _write(body, 120, "Section 1.1. What is in scope", 11)
    _write(body, 160, "See section 1.1. This sentence is not a heading.", 10.5)

    appendix_opener = document.new_page(width=960, height=540)
    _write(appendix_opener, 200, "7", 80)
    _write(appendix_opener, 280, "Section 7.", 30)
    _write(appendix_opener, 330, "Appendix", 26)

    appendix_body = document.new_page(width=960, height=540)
    _write(appendix_body, 40, "7 | Windows", 17)
    _write(appendix_body, 120, "Appendix 7.1. Overlapping windows", 11)
    _write(appendix_body, 200, "Appendix 7.4", 10.5)

    figure = document.new_page(width=960, height=540)
    _write(figure, 40, "7 | Appendix 7.2. Condition scale", 17)
    _write(figure, 120, "Figure 7.2. Condition scale for distribution mains.", 11)

    rules = document.new_page(width=960, height=540)
    _write(rules, 40, "7 | Rules carried by the appendix", 17)

    payload = document.tobytes()
    document.close()
    return payload


def test_synthetic_deck_keeps_sections_and_appendices_in_order(synthetic_pdf: bytes):
    structure = extract_structure(synthetic_pdf, filename="mini.pdf")

    assert structure.document.page_count == 7
    assert structure.document.standard_id == "NCS-WMG-2024"
    assert structure.document.issued_on == "12 MARCH 2024"
    assert [
        (node.kind, node.identifier, node.title, node.start_page, node.end_page, node.parent_identifier)
        for node in structure.nodes
    ] == [
        ("front_matter", None, "PRACTICE RULES: CONDITION GRADING", 1, 1, None),
        ("section", "1", "Scope of the rules", 2, 3, None),
        ("subsection", "1.1", "What is in scope", 3, 3, "1"),
        ("section", "7", "Appendix", 4, 7, None),
        ("appendix", "7.1", "Overlapping windows", 5, 5, "7"),
        ("appendix", "7.2", "Condition scale", 6, 6, "7"),
        ("appendix", None, "Rules carried by the appendix", 7, 7, "7"),
    ]


def test_a_different_document_is_outlined_from_its_own_headings():
    document = pymupdf.open()
    cover = document.new_page(width=595, height=842)
    cover.insert_text(pymupdf.Point(72, 160), "Note de reseau", fontsize=28, fontname="helv")
    chapter = document.new_page(width=595, height=842)
    chapter.insert_text(pymupdf.Point(72, 80), "Chapitre 1. Objet", fontsize=18, fontname="helv")
    chapter.insert_text(
        pymupdf.Point(72, 120),
        "Le texte du chapitre tient en une phrase assez longue pour le corps.",
        fontsize=11,
        fontname="helv",
    )
    chapter.insert_text(pymupdf.Point(72, 160), "1.1 Limites", fontsize=14, fontname="helv")
    annex = document.new_page(width=595, height=842)
    annex.insert_text(pymupdf.Point(72, 80), "Annexe A. Registres", fontsize=18, fontname="helv")
    payload = document.tobytes()
    document.close()

    structure = extract_structure(payload, filename="note.pdf")
    assert structure.document.standard_id is None
    assert [
        (node.kind, node.identifier, node.title)
        for node in structure.nodes
        if node.kind != "front_matter"
    ] == [
        ("section", "1", "Objet"),
        ("subsection", "1.1", "Limites"),
        ("appendix", "A", "Registres"),
    ]
    assert all(node.title != "Context, objectives and scope" for node in structure.nodes)


def test_outline_is_used_when_the_pages_have_no_headings():
    document = pymupdf.open()
    first = document.new_page(width=595, height=842)
    first.insert_text(pymupdf.Point(72, 80), "Du texte sans titre de partie.", fontsize=11, fontname="helv")
    second = document.new_page(width=595, height=842)
    second.insert_text(pymupdf.Point(72, 80), "Encore du texte.", fontsize=11, fontname="helv")
    document.set_toc([[1, "Purpose", 1], [2, "Limits", 1], [1, "Annexe B. Records", 2]])
    payload = document.tobytes()
    document.close()

    structure = extract_structure(payload, filename="bookmarked.pdf")
    assert [(node.kind, node.title) for node in structure.nodes] == [
        ("section", "Purpose"),
        ("subsection", "Limits"),
        ("appendix", "Records"),
    ]


def test_api_rejects_a_file_that_is_not_a_pdf():
    response = client.post(
        "/api/decks/structure",
        files={"file": ("notes.txt", b"not a pdf", "text/plain")},
    )
    assert response.status_code == 400


def test_api_returns_the_structure(synthetic_pdf: bytes):
    response = client.post(
        "/api/decks/structure",
        files={"file": ("mini.pdf", synthetic_pdf, "application/pdf")},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["document"]["page_count"] == 7
    assert [node["identifier"] for node in body["nodes"]] == [
        None,
        "1",
        "1.1",
        "7",
        "7.1",
        "7.2",
        None,
    ]
    assert body["readings"] == []


def test_condition_grading_deck_structure_in_deck_order():
    if not SAMPLE.is_file():
        pytest.skip("samples/condition-grading.pdf is not in the project")
    structure = extract_structure(SAMPLE.read_bytes(), filename=SAMPLE.name)

    assert structure.document.page_count == 34
    assert structure.document.standard_id == "NCS-WMG-2024"
    assert structure.document.issued_on == "12 MARCH 2024"
    assert [
        (node.kind, node.identifier, node.title, node.start_page, node.end_page, node.parent_identifier)
        for node in structure.nodes
    ] == [
        (
            "front_matter",
            None,
            "PRACTICE RULES: CONDITION GRADING OF WATER MAINS",
            1,
            1,
            None,
        ),
        ("front_matter", None, "Document content", 2, 2, None),
        ("front_matter", None, "Document version", 3, 3, None),
        ("front_matter", None, "Standard amendments", 4, 4, None),
        ("section", "1", "Context, objectives and scope", 5, 8, None),
        ("section", "2", "Overview of the grading process", 9, 10, None),
        ("section", "3", "Definitions", 11, 14, None),
        ("section", "4", "Definition of condition grades", 15, 17, None),
        ("subsection", "4.1", "Mapping a segment", 16, 17, "4"),
        ("section", "5", "Construction of the inspection sample", 18, 23, None),
        ("subsection", "5.1", "Cutting the inspection sample", 19, 19, "5"),
        ("subsection", "5.2", "Homogeneity of a condition grade", 20, 23, "5"),
        ("section", "6", "Calculation of observed failure rates", 24, 29, None),
        ("subsection", "6.1", "The yearly failure rate", 25, 25, "6"),
        ("subsection", "6.2", "The margin of caution", 26, 29, "6"),
        ("section", "7", "Appendix", 30, 34, None),
        ("appendix", "7.1", "Overlapping inspection windows", 31, 31, "7"),
        ("appendix", "7.2", "Condition scale", 32, 32, "7"),
        ("appendix", "7.3", "Retention of grade records", 33, 33, "7"),
        ("appendix", "7.4", "Flushing after a repair", 33, 33, "7"),
        ("appendix", None, "Rules carried by the appendix", 34, 34, "7"),
    ]
    orders = [node.order for node in structure.nodes]
    assert orders == list(range(1, len(orders) + 1))
    for node in structure.nodes:
        assert node.start_page <= node.end_page
