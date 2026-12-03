from pathlib import Path

import pymupdf
import pytest

from app.items import extract_items

SAMPLE = Path(__file__).resolve().parents[1] / "samples" / "condition-grading.pdf"


def _put(page: pymupdf.Page, x: float, y: float, text: str, size: float = 10) -> None:
    page.insert_text(pymupdf.Point(x, y), text, fontsize=size, fontname="helv")


def test_items_follow_printed_identifiers_across_a_page_break():
    document = pymupdf.open()
    first = document.new_page(width=960, height=540)
    _put(first, 50, 90, "ID", 9)
    _put(first, 98, 90, "CONCEPT", 9)
    _put(first, 216, 90, "DEFINITION", 9)
    _put(first, 700, 90, "REFERENCE", 9)
    _put(first, 50, 120, "1.1")
    _put(first, 98, 120, "Term")
    _put(first, 216, 120, "A defined term.")
    _put(first, 700, 120, "NCS")
    _put(first, 228, 136, "It stays defined.")

    _put(first, 50, 200, "ID", 9)
    _put(first, 98, 200, "PRINCIPLES", 9)
    _put(first, 700, 200, "REFERENCE", 9)
    _put(first, 50, 230, "2.1")
    _put(first, 98, 230, "Do the thing.")
    _put(first, 110, 246, "Do it again.")

    second = document.new_page(width=960, height=540)
    _put(second, 50, 90, "ID", 9)
    _put(second, 98, 90, "PRINCIPLES", 9)
    _put(second, 700, 90, "REFERENCE", 9)
    _put(second, 110, 120, "Still the same principle.")
    _put(second, 50, 150, "2.2")
    _put(second, 98, 150, "A second principle.")

    payload = document.tobytes()
    document.close()

    definitions, principles = extract_items(payload)
    assert [(item.identifier, item.concept, item.wording, item.reference, item.page) for item in definitions] == [
        ("1.1", "Term", "A defined term. It stays defined.", "NCS", 1)
    ]
    assert [(item.identifier, item.wording, item.page) for item in principles] == [
        ("2.1", "Do the thing. Do it again. Still the same principle.", 1),
        ("2.2", "A second principle.", 2),
    ]


def test_items_are_read_from_a_document_that_is_not_the_grading_deck():
    document = pymupdf.open()
    prose = document.new_page(width=595, height=842)
    prose.insert_text(pymupdf.Point(72, 80), "Definitions", fontsize=16, fontname="helv")
    prose.insert_text(pymupdf.Point(72, 110), "D1 Zone de pression", fontsize=11, fontname="helv")
    prose.insert_text(pymupdf.Point(72, 130), "Une zone servie par un seul registre.", fontsize=11, fontname="helv")
    prose.insert_text(pymupdf.Point(72, 170), "Principes", fontsize=16, fontname="helv")
    prose.insert_text(pymupdf.Point(72, 200), "P1 Une seule note", fontsize=11, fontname="helv")
    prose.insert_text(pymupdf.Point(72, 220), "Le dossier garde une seule note.", fontsize=11, fontname="helv")
    table = document.new_page(width=960, height=540)
    for x, label in ((50, "Id"), (98, "Terme"), (216, "Définition"), (700, "Source")):
        table.insert_text(pymupdf.Point(x, 90), label, fontsize=9, fontname="helv")
    table.insert_text(pymupdf.Point(50, 120), "A1", fontsize=10, fontname="helv")
    table.insert_text(pymupdf.Point(98, 120), "Reseau", fontsize=10, fontname="helv")
    table.insert_text(pymupdf.Point(216, 120), "Un ensemble de conduites.", fontsize=10, fontname="helv")
    table.insert_text(pymupdf.Point(700, 120), "Ville", fontsize=10, fontname="helv")
    payload = document.tobytes()
    document.close()

    definitions, principles = extract_items(payload)
    assert [(item.identifier, item.concept, item.wording) for item in definitions] == [
        ("D1", "Zone de pression", "Une zone servie par un seul registre."),
        ("A1", "Reseau", "Un ensemble de conduites."),
    ]
    assert definitions[1].reference == "Ville"
    assert [(item.identifier, item.concept, item.wording) for item in principles] == [
        ("P1", "Une seule note", "Le dossier garde une seule note."),
    ]


def test_condition_grading_definitions_and_principles():
    if not SAMPLE.is_file():
        pytest.skip("samples/condition-grading.pdf is not in the project")
    definitions, principles = extract_items(SAMPLE.read_bytes())

    assert [item.identifier for item in definitions] == [
        "3.1",
        "3.2",
        "3.3",
        "3.4",
        "3.5",
        "3.6",
        "3.7",
        "Missing year",
        "Exclusion",
        "Merged grade",
    ]
    grade = definitions[0]
    assert grade.concept == "Condition grade"
    assert grade.wording.startswith("A band on the network scale")
    assert "See section 4 for the scale" in grade.wording
    assert grade.reference == "NCS"
    assert grade.page == 12
    assert definitions[1].reference == "PMA, art. 18"
    assert definitions[6].concept == "Thin year"
    assert "90 days" in definitions[7].wording

    assert [item.identifier for item in principles] == [
        "3.7",
        "4.1",
        "4.2",
        "4.3",
        "5.1",
        "5.2",
        "5.3",
        "5.4",
        "6.1",
        "6.2",
        "6.2 (bis)",
        "6.2 (ter)",
        "6.2 (quater)",
        "6.3",
        "6.4",
        "6.5 (a)",
        "6.5 (b)",
        "4.3",
        "7.5",
        "7.6",
        "7.7",
    ]
    by_id = {}
    for item in principles:
        by_id.setdefault(item.identifier, []).append(item)

    assert by_id["3.7"][0].wording.startswith("A thin year is named")
    assert "appendix 7.2" in by_id["4.2"][0].wording
    assert "follows principle 4.1." in by_id["4.2"][0].wording
    assert [item.page for item in by_id["4.3"]] == [17, 29]
    assert by_id["4.3"][0].wording.startswith("All segments of the same material")
    assert by_id["4.3"][1].wording.startswith("A year that is missing")
    assert "unknown material is listed and excluded" in by_id["5.2"][0].wording
    assert "unknown material" not in by_id["5.1"][0].wording
    assert by_id["5.2"][0].reference == "NCS"
    assert by_id["5.2"][0].page == 22
    assert by_id["5.3"][0].reference == "Appendix 7.4"
    assert by_id["6.4"][0].reference == "NCS-TRK-2019, §3"
    assert "beside the rate." in by_id["7.7"][0].wording
    assert all(item.wording for item in definitions)
    assert all(item.wording for item in principles)
