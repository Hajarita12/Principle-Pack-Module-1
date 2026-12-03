from pathlib import Path

import pymupdf
import pytest
from fastapi.testclient import TestClient

from app.items import extract_items
from app.main import app
from app.reading import _first_sentence, _hits, _reference_hits, enrich_readings, highlight_reading
from app.schemas import SourceItem, StructureNode
from app.structure import extract_structure

SAMPLE = Path(__file__).resolve().parents[1] / "samples" / "condition-grading.pdf"
client = TestClient(app)


def _write(page: pymupdf.Page, y: float, text: str, size: float) -> None:
    page.insert_text(pymupdf.Point(72, y), text, fontsize=size, fontname="helv")


def _source_pdf() -> bytes:
    document = pymupdf.open()
    section = document.new_page(width=960, height=540)
    _write(section, 80, "Section 4.", 28)
    _write(section, 140, "Definition of condition grades", 22)
    _write(section, 210, "A condition grade is read from one scale for the whole zone.", 11)

    subsection = document.new_page(width=960, height=540)
    _write(subsection, 80, "Section 4.1. Mapping a segment", 18)
    _write(subsection, 150, "Mapping assigns each segment to one band on the network scale.", 11)

    annex = document.new_page(width=960, height=540)
    _write(annex, 80, "Annexe A. Registres", 18)
    _write(annex, 150, "The register lists every zone that was served.", 11)

    payload = document.tobytes()
    document.close()
    return payload


def _nodes() -> list[StructureNode]:
    return [
        StructureNode(order=1, kind="section", identifier="4", title="Definition of condition grades", start_page=1, end_page=1),
        StructureNode(order=2, kind="subsection", identifier="4.1", title="Mapping a segment", start_page=2, end_page=2, parent_identifier="4"),
        StructureNode(order=3, kind="appendix", identifier="A", title="Registres", start_page=3, end_page=3, parent_identifier="4"),
    ]


def _definitions() -> list[SourceItem]:
    return [
        SourceItem(order=1, kind="definition", identifier="3.1", concept="Condition grade", wording="A band on the network scale that groups segments with a similar long-run failure rate.", page=1),
        SourceItem(order=2, kind="definition", identifier="3.2", concept="Failure", wording="An unplanned loss of containment on a water main that requires a crew.", page=1),
        SourceItem(order=3, kind="definition", identifier="3.4", concept="Long-run failure rate", wording="The arithmetic mean of the yearly failure rates across the inspection window.", page=1),
        SourceItem(order=4, kind="definition", identifier="D1", concept="Zone de pression", wording="Une zone servie par un seul registre de distribution.", page=1),
    ]


def _principle(order: int, identifier: str, wording: str, reference: str | None = None) -> SourceItem:
    return SourceItem(
        order=order,
        kind="principle",
        identifier=identifier,
        wording=wording,
        reference=reference,
        page=1,
    )


def test_named_targets_are_copied_and_absent_ones_stay_unresolved():
    readings = enrich_readings(
        _source_pdf(),
        _nodes(),
        _definitions(),
        [
            _principle(
                1,
                "P1",
                "The zone de pression follows principle P2. See section 4.1 and annexe A. See section 9.",
                "NCS",
            ),
            _principle(2, "P2", "One note is kept for the whole inspection window.", "EXT-DOC-2019, §4"),
            _principle(3, "4.1", "See principle 4.1."),
            _principle(4, "P4", "Use the long-run failure rate before the band is read."),
        ],
        "NCS-WMG-2024",
    )

    first = readings[0]
    assert [(item.kind, item.identifier, item.sentence) for item in first.sentences] == [
        ("definition", "D1", "Une zone servie par un seul registre de distribution."),
        ("principle", "P2", "One note is kept for the whole inspection window."),
        ("subsection", "4.1", "Mapping assigns each segment to one band on the network scale."),
        ("appendix", "A", "The register lists every zone that was served."),
    ]
    assert [(item.citation, item.kind) for item in first.unresolved] == [("section 9", "section")]
    assert "\n" not in first.paragraph
    assert first.paragraph == (
        "The zone de pression (Une zone servie par un seul registre de distribution.) "
        "follows principle P2 (One note is kept for the whole inspection window.). "
        "See section 4.1 (Mapping assigns each segment to one band on the network scale.) "
        "and annexe A (The register lists every zone that was served.). "
        'See section 9 (Unresolved: "section 9" is not in the deck.).'
    )
    assert readings[1].paragraph == (
        "One note is kept for the whole inspection window. "
        '(Unresolved: "EXT-DOC-2019, §4" is not in the deck.)'
    )
    assert readings[2].paragraph == readings[2].wording
    assert all(item.citation.casefold() != "ncs" for item in first.unresolved)

    assert readings[1].sentences == []
    assert readings[1].unresolved[0].citation == "EXT-DOC-2019, §4"
    assert readings[1].unresolved[0].kind == "document"

    assert readings[2].sentences == []
    assert readings[2].unresolved == []

    assert [(item.kind, item.identifier) for item in readings[3].sentences] == [
        ("definition", "3.4"),
    ]


def test_a_dotted_number_does_not_end_the_sentence():
    assert (
        _first_sentence("Figure 7.2. Condition scale for distribution mains.")
        == "Figure 7.2. Condition scale for distribution mains."
    )


def test_two_columns_are_read_one_after_the_other():
    document = pymupdf.open()
    page = document.new_page(width=960, height=540)
    page.insert_text(pymupdf.Point(72, 80), "Section 2. Method", fontsize=16, fontname="helv")
    page.insert_text(pymupdf.Point(520, 80), "Side note.", fontsize=11, fontname="helv")
    page.insert_text(
        pymupdf.Point(72, 130),
        "The method keeps one note for the whole window.",
        fontsize=11,
        fontname="helv",
    )
    page.insert_text(
        pymupdf.Point(520, 130),
        "This side note is a different column.",
        fontsize=11,
        fontname="helv",
    )
    payload = document.tobytes()
    document.close()
    readings = enrich_readings(
        payload,
        [
            StructureNode(
                order=1,
                kind="section",
                identifier="2",
                title="Method",
                start_page=1,
                end_page=1,
            )
        ],
        [],
        [_principle(1, "P1", "See section 2.")],
    )
    assert readings[0].sentences[0].sentence == "The method keeps one note for the whole window."


def test_a_wrapped_sentence_stops_before_the_next_paragraph():
    document = pymupdf.open()
    page = document.new_page(width=960, height=540)
    page.insert_text(pymupdf.Point(72, 80), "Section 2. Method", fontsize=16, fontname="helv")
    page.insert_text(pymupdf.Point(72, 120), "NORTHLINE CIVIC STANDARDS", fontsize=11, fontname="helv")
    page.insert_text(
        pymupdf.Point(72, 160),
        "Where the window is short, add the margin before the grade is",
        fontsize=11,
        fontname="helv",
    )
    page.insert_text(pymupdf.Point(72, 178), "read.", fontsize=11, fontname="helv")
    page.insert_text(pymupdf.Point(72, 210), "Write that margin beside the rate.", fontsize=11, fontname="helv")
    payload = document.tobytes()
    document.close()
    readings = enrich_readings(
        payload,
        [
            StructureNode(
                order=1,
                kind="section",
                identifier="2",
                title="Method",
                start_page=1,
                end_page=1,
            )
        ],
        [],
        [_principle(1, "P1", "See section 2.")],
    )
    assert readings[0].sentences[0].sentence == (
        "Where the window is short, add the margin before the grade is read."
    )


def test_the_added_sentence_and_the_word_it_explains_share_a_color():
    html = highlight_reading(
        "Every segment receives one grade. See section 5.",
        [
            {
                "citation": "segment",
                "sentence": "A length of water main.",
                "kind": "definition",
                "identifier": "3.6",
                "title": "Segment",
                "page": 13,
            },
            {
                "citation": "section 5",
                "sentence": "The sample is counted here.",
                "kind": "section",
                "identifier": "5",
                "title": "Construction of the inspection sample",
                "page": 19,
            },
        ],
        [{"citation": "section 9", "kind": "section"}],
    )
    assert html.count("#fde68a") == 2
    assert html.count("#bfdbfe") == 2
    assert html.count("#fecaca") == 1
    assert "(A length of water main.)" in html
    assert "(The sample is counted here.)" in html
    assert "(Unresolved:" in html
    segment = html.index("#fde68a")
    assert html.index(">segment<", segment) < html.index("(A length of water main.)", segment)
    assert html.index("(A length of water main.)", segment) < html.index("receives one grade")


def test_a_dotted_section_does_not_also_cite_its_parent():
    hits = _hits("See section 4.1 and principle 6.2 (bis). This appendix does not apply.", [])
    assert [(hit.kind, hit.key) for hit in hits] == [
        ("section", "4.1"),
        ("principle", "6.2 (bis)"),
    ]


def test_a_reference_to_this_standard_is_not_an_unresolved_document():
    hits, document = _reference_hits("Appendix 7.4", "NCS-WMG-2024")
    assert document is None
    assert [(hit.kind, hit.key) for hit in hits] == [("appendix", "7.4")]
    assert _reference_hits("NCS", "NCS-WMG-2024")[1] is None
    assert _reference_hits("PMA, art. 18", "NCS-WMG-2024")[1] == "PMA, art. 18"


def test_the_same_identifier_printed_twice_brings_both_principles():
    document = pymupdf.open()
    document.new_page()
    payload = document.tobytes()
    document.close()
    readings = enrich_readings(
        payload,
        [],
        [],
        [
            _principle(1, "4.3", "See principle 4.3 once more."),
            SourceItem(order=2, kind="principle", identifier="4.3", wording="All segments of the same material use one scale.", page=17),
            SourceItem(order=3, kind="principle", identifier="4.3", wording="A year that is missing is named in the file.", page=29),
        ],
    )
    brought = readings[0].sentences
    assert [item.sentence for item in brought] == [
        "All segments of the same material use one scale.",
        "A year that is missing is named in the file.",
    ]
    assert readings[0].unresolved == []


def test_the_api_returns_an_enriched_reading_for_each_principle():
    document = pymupdf.open()
    cover = document.new_page(width=960, height=540)
    _write(cover, 70, "NCS-WMG-2024", 14)
    _write(cover, 140, "Section 2.", 28)
    _write(cover, 190, "Method", 22)
    _write(cover, 250, "The method keeps one note for the whole window.", 11)
    table = document.new_page(width=960, height=540)
    for x, label in ((50, "ID"), (98, "PRINCIPLES"), (700, "REFERENCE")):
        table.insert_text(pymupdf.Point(x, 90), label, fontsize=9, fontname="helv")
    table.insert_text(pymupdf.Point(50, 140), "2.1", fontsize=10, fontname="helv")
    table.insert_text(pymupdf.Point(98, 140), "Do the thing and follow principle 2.2.", fontsize=10, fontname="helv")
    table.insert_text(pymupdf.Point(700, 140), "NCS", fontsize=10, fontname="helv")
    table.insert_text(pymupdf.Point(50, 190), "2.2", fontsize=10, fontname="helv")
    table.insert_text(pymupdf.Point(98, 190), "A second principle stays written here.", fontsize=10, fontname="helv")

    payload = document.tobytes()
    document.close()

    response = client.post(
        "/api/decks/structure",
        files={"file": ("note.pdf", payload, "application/pdf")},
    )
    assert response.status_code == 200
    body = response.json()
    assert [item["identifier"] for item in body["principles"]] == ["2.1", "2.2"]
    readings = {item["identifier"]: item for item in body["readings"]}
    brought = readings["2.1"]["sentences"]
    assert [(item["kind"], item["identifier"], item["sentence"]) for item in brought] == [
        ("principle", "2.2", "A second principle stays written here."),
    ]
    assert readings["2.1"]["unresolved"] == []
    section = next(node for node in body["nodes"] if node["identifier"] == "2")
    assert section["title"] == "Method"
    assert readings["2.2"]["sentences"] == []
    assert readings["2.2"]["unresolved"] == []


def test_condition_grading_readings_quote_the_deck_and_keep_section_9_open():
    if not SAMPLE.is_file():
        pytest.skip("samples/condition-grading.pdf is not in the project")
    payload = SAMPLE.read_bytes()
    structure = extract_structure(payload, filename=SAMPLE.name)
    definitions, principles = extract_items(payload)
    readings = enrich_readings(
        payload,
        structure.nodes,
        definitions,
        principles,
        structure.document.standard_id,
    )
    assert [item.identifier for item in readings] == [item.identifier for item in principles]

    by_id: dict[str, list] = {}
    for reading in readings:
        by_id.setdefault(reading.identifier, []).append(reading)

    scale = by_id["4.2"][0]
    principle = next(item for item in scale.sentences if item.identifier == "4.1")
    appendix = next(item for item in scale.sentences if item.identifier == "7.2")
    assert principle.kind == "principle"
    assert principle.sentence.startswith("Every segment receives exactly one condition grade")
    assert appendix.kind == "appendix"
    assert appendix.page == 32
    assert not any(item.citation.casefold() == "ncs" for item in scale.unresolved)

    missing = by_id["6.4"][0]
    assert any(item.citation.casefold() == "section 9" for item in missing.unresolved)
    assert any("NCS-TRK-2019" in item.citation for item in missing.unresolved)
    assert all(item.identifier != "9" for item in missing.sentences)

    linked = by_id["5.3"][0]
    assert {item.identifier for item in linked.sentences if item.kind == "principle"} >= {"5.1", "5.2"}
    assert any(item.kind == "appendix" and item.identifier == "7.4" for item in linked.sentences)

    pools: dict[tuple[str, str], list[str]] = {}
    for item in definitions + principles:
        pools.setdefault((item.kind, item.identifier), []).append(item.wording)
    for reading in readings:
        for sentence in reading.sentences:
            if sentence.kind in {"definition", "principle"}:
                assert any(sentence.sentence in wording for wording in pools[(sentence.kind, sentence.identifier)])
            assert sentence.sentence
        assert all(item.citation.casefold() != "ncs" for item in reading.unresolved)
