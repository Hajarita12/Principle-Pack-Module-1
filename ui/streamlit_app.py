"""Local screen: upload a deck and show its structure, items and enriched readings."""

from __future__ import annotations

import base64
import importlib
import os
import sys
from pathlib import Path

import httpx
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import app.reading as reading
import app.review as review

importlib.reload(reading)
importlib.reload(review)
highlight_reading = reading.highlight_reading
pack_is_validated = review.pack_is_validated

API_BASE = os.environ.get("PRINCIPLE_PACK_API", "http://127.0.0.1:8000")
api_base = API_BASE

KIND_LABEL = {
    "front_matter": "Opening",
    "section": "Section",
    "subsection": "Subsection",
    "appendix": "Appendix",
    "definition": "Definition",
    "principle": "Principle",
    "document": "Document",
}


st.set_page_config(
    page_title="Principle Pack",
    page_icon="●",
    layout="centered",
    initial_sidebar_state="expanded",
)

st.markdown(
    """
    <style>
      .stApp {
        background:
          radial-gradient(900px 280px at 10% -10%, rgba(31, 111, 84, 0.08), transparent 60%),
          #f6f4ef;
      }
      .block-container {
        padding-top: 2.2rem;
        padding-bottom: 4rem;
        max-width: 820px;
      }
      [data-testid="stHeader"] {
        background: transparent;
      }
      [data-testid="stDecoration"] {
        background-image: linear-gradient(90deg, #1f6f54, #c4a574);
        height: 3px;
      }
      h1 {
        font-family: Georgia, "Iowan Old Style", Palatino, serif;
        font-weight: 500;
        letter-spacing: -0.03em;
        color: #1c1917;
        margin-bottom: 0.2rem;
      }
      h2, h3 {
        font-family: Georgia, "Iowan Old Style", Palatino, serif;
        font-weight: 500;
        letter-spacing: -0.02em;
        color: #1c1917;
      }
      .pp-kicker {
        margin: 0;
        color: #1f6f54;
        font-size: 0.74rem;
        font-weight: 650;
        letter-spacing: 0.16em;
        text-transform: uppercase;
      }
      .pp-lead {
        margin: 0.35rem 0 1.4rem;
        color: #5c564e;
        font-size: 1.02rem;
        line-height: 1.55;
      }
      .pp-col {
        color: #8a8378;
        font-size: 0.72rem;
        font-weight: 650;
        letter-spacing: 0.12em;
        text-transform: uppercase;
      }
      [data-testid="stSidebar"] {
        border-right: 1px solid #e4dfd4;
        background: #f3f0e8;
      }
      [data-testid="stSidebar"] h2 {
        font-size: 0.78rem;
        letter-spacing: 0.14em;
        text-transform: uppercase;
        color: #6d675e;
      }
      [data-testid="stVerticalBlockBorderWrapper"] {
        background: #fffdf9;
        border: 1px solid #e6e1d6 !important;
        border-radius: 16px !important;
        box-shadow: 0 1px 2px rgba(28, 25, 23, 0.04);
      }
      [data-testid="stFileUploader"] {
        background: #fffdf9;
        border: 1px dashed #d5cfc3;
        border-radius: 16px;
        padding: 0.4rem 0.7rem 0.7rem;
      }
      .stButton > button {
        border-radius: 999px;
        border-color: #d9d3c7;
        font-weight: 600;
      }
      .stButton > button[data-testid="stBaseButton-primary"] {
        background: #1f6f54;
        border-color: #1f6f54;
        color: #ffffff !important;
      }
      .stButton > button[data-testid="stBaseButton-primary"] p {
        color: #ffffff !important;
      }
      [data-testid="stText"] {
        background: #f7f3ea;
        border-left: 3px solid #1f6f54;
        border-radius: 0 12px 12px 0;
        padding: 0.85rem 1rem;
        white-space: pre-wrap;
        font-family: Georgia, "Iowan Old Style", Palatino, serif;
        font-size: 0.98rem;
        line-height: 1.55;
        color: #1c1917;
      }
      [data-testid="stImage"] img {
        border-radius: 12px;
        border: 1px solid #e6e1d6;
      }
      [data-testid="stAlert"] {
        border-radius: 12px;
      }
      footer { display: none; }
    </style>
    """,
    unsafe_allow_html=True,
)

st.markdown('<p class="pp-kicker">Practice rules</p>', unsafe_allow_html=True)
st.title("Principle Pack")
st.markdown(
    '<p class="pp-lead">Read a deck, agree each principle, keep the validated pack, '
    "and evaluate other documents against it.</p>",
    unsafe_allow_html=True,
)


def page_span(start: int, end: int) -> str:
    if start == end:
        return f"page {start}"
    return f"pages {start}–{end}"


def render_structure(payload: dict) -> None:
    document = payload["document"]
    nodes = payload["nodes"]
    title = document.get("title") or document.get("filename")
    details = [f"{document['page_count']} pages", f"{len(nodes)} items"]
    if document.get("standard_id"):
        details.insert(0, document["standard_id"])
    if document.get("issued_on"):
        details.append(document["issued_on"])

    st.subheader(title)
    st.write(" · ".join(details))
    st.write(
        f"Read in deck order, from page 1 to page {document['page_count']}."
    )

    st.subheader("Structure")
    if not nodes:
        st.info("No section or appendix was found in this PDF.")
    else:
        _render_nodes(nodes)

    _render_items("Definitions", payload.get("definitions") or [], None)
    readings = {item["order"]: item for item in payload.get("readings") or []}
    _render_items("Principles", payload.get("principles") or [], readings)


def _render_nodes(nodes: list[dict]) -> None:
    header = st.columns([0.7, 1.6, 0.9, 4.2, 1.6])
    for column, label in zip(header, ("#", "Type", "Id", "Title", "Pages")):
        column.markdown(f'<span class="pp-col">{label}</span>', unsafe_allow_html=True)

    for node in nodes:
        nested = node.get("parent_identifier") is not None
        columns = st.columns([0.7, 1.6, 0.9, 4.2, 1.6])
        indent = "↳ " if nested else ""
        columns[0].write(str(node["order"]))
        columns[1].write(KIND_LABEL.get(node["kind"], node["kind"]))
        columns[2].write(node["identifier"] or "—")
        columns[3].write(f"{indent}{node['title']}")
        columns[4].write(page_span(node["start_page"], node["end_page"]))


def _render_items(title: str, items: list[dict], readings: dict | None) -> None:
    st.subheader(title)
    if not items:
        st.info(f"No {title.lower()} were found in this deck.")
        return
    st.write(f"{len(items)} items, in deck order.")
    if readings is not None:
        _render_pack(items)
    for item in items:
        with st.container(border=True):
            label = f"**{item['identifier']}**"
            if item.get("concept") and item["concept"] != item["identifier"]:
                label = f"{label} · {item['concept']}"
            st.markdown(f"{label} · page {item['page']}")
            st.write(item["wording"])
            if item.get("reference"):
                st.caption(f"Reference: {item['reference']}")
            if readings is not None:
                _render_reading(readings.get(item["order"]), item["order"])
                _render_review(item["order"], readings.get(item["order"]))


def _render_reading(reading: dict | None, order: int) -> None:
    if reading is None and not (st.session_state.get("revised") or {}).get(order):
        return
    figure = (reading or {}).get("figure") or {}
    encoded = figure.get("image_base64")
    if encoded:
        st.image(base64.b64decode(encoded))
        st.caption("The body of this principle is this figure, kept with its wording.")
    revised = (st.session_state.get("revised") or {}).get(order)
    if revised:
        st.markdown("**Enriched reading**")
        st.write(revised)
        st.caption("Revised from the reviewer's note.")
        return
    if reading is None:
        return
    st.markdown("**Enriched reading**")
    interpretation = (reading.get("interpretation") or "").strip()
    if interpretation:
        st.write(interpretation)
    if encoded or interpretation:
        return
    sentences = reading.get("sentences") or []
    unresolved = reading.get("unresolved") or []
    if sentences or unresolved:
        st.markdown(
            highlight_reading(reading.get("wording") or "", sentences, unresolved),
            unsafe_allow_html=True,
        )
        st.caption(
            "The same color marks a named word and its explanation in parentheses. "
            "The principle sentence stays intact. Red marks a target the deck does not contain."
        )
    elif not interpretation:
        st.caption("This wording names no other concept, principle, section or appendix.")


def _reviews() -> dict:
    return st.session_state.setdefault("reviews", {})


def _clear_review() -> None:
    st.session_state["reviews"] = {}
    st.session_state["revised"] = {}


def _render_pack(items: list[dict]) -> None:
    orders = [item["order"] for item in items]
    decisions = _reviews()
    accepted = sum(1 for order in orders if decisions.get(order) == review.ACCEPTED)
    returned = sum(1 for order in orders if decisions.get(order) == review.RETURNED)
    if pack_is_validated(orders, decisions):
        st.success("Pack validated. Every principle has been accepted.")
        if st.button("Save the validated pack", key="save-pack", type="primary"):
            _save_current()
        return
    message = f"Pack not validated. {accepted} of {len(orders)} principles accepted."
    if returned:
        message = f"{message} {returned} returned for revision."
    st.warning(message)


def _current_reading(order: int, reading: dict | None) -> str:
    revised = (st.session_state.get("revised") or {}).get(order)
    if revised:
        return revised
    if not reading:
        return ""
    interpretation = (reading.get("interpretation") or "").strip()
    if interpretation:
        return interpretation
    return (reading.get("paragraph") or reading.get("wording") or "").strip()


def _render_review(order: int, reading: dict | None) -> None:
    decision = _reviews().get(order)
    if decision == review.ACCEPTED:
        st.badge("Accepted", color="green")
    elif decision == review.RETURNED:
        st.badge("Returned for revision", color="orange")
    else:
        st.badge("Open", color="gray")
    accept, revise = st.columns(2)
    if accept.button("Accept", key=f"accept-{order}", type="primary"):
        _reviews()[order] = review.ACCEPTED
        st.rerun()
    if revise.button("Return for revision", key=f"return-{order}"):
        _reviews()[order] = review.RETURNED
        st.rerun()
    if decision != review.RETURNED:
        return
    note = st.text_area(
        "What is wrong with this enriched reading?",
        key=f"note-{order}",
    )
    if st.button("Revise the reading", key=f"revise-{order}", disabled=not note.strip()):
        _revise(order, reading, note.strip())


def _revise(order: int, reading: dict | None, note: str) -> None:
    text = _current_reading(order, reading)
    try:
        response = httpx.post(
            f"{api_base.rstrip('/')}/api/readings/revise",
            json={"text": text, "note": note},
            timeout=90,
        )
    except httpx.HTTPError as exc:
        st.error(f"The backend did not respond: {exc}")
        return
    if response.status_code != 200:
        detail = response.text
        try:
            detail = response.json().get("detail", detail)
        except ValueError:
            pass
        st.error(str(detail))
        return
    st.session_state.setdefault("revised", {})[order] = response.json()["text"]
    st.rerun()


def _save_current() -> None:
    structure = st.session_state.get("structure") or {}
    reviews = _reviews()
    revised = st.session_state.get("revised") or {}
    try:
        response = httpx.post(
            f"{api_base.rstrip('/')}/api/library/packs",
            json={
                "document": structure.get("document"),
                "nodes": structure.get("nodes") or [],
                "definitions": structure.get("definitions") or [],
                "principles": structure.get("principles") or [],
                "readings": structure.get("readings") or [],
                "decisions": {str(key): value for key, value in reviews.items()},
                "revised": {str(key): value for key, value in revised.items()},
                "source_pdf_base64": _source_pdf_base64(),
            },
            timeout=60,
        )
    except httpx.HTTPError as exc:
        st.error(f"The backend did not respond: {exc}")
        return
    if response.status_code != 200:
        st.error(_detail(response))
        return
    st.session_state["library_notice"] = "Saved in the library."
    st.rerun()


def _source_pdf_base64() -> str | None:
    raw = st.session_state.get("source_pdf")
    if not raw:
        return None
    return base64.b64encode(raw).decode("ascii")


def _detail(response: httpx.Response) -> str:
    detail = response.text
    try:
        detail = response.json().get("detail", detail)
    except ValueError:
        pass
    return str(detail)


def _render_saved(pack: dict) -> None:
    document = pack["document"]
    st.subheader(document.get("title") or document.get("filename") or "Saved pack")
    details = [f"Saved {str(pack['saved_at']).replace('T', ' ')[:16]}"]
    if document.get("standard_id"):
        details.insert(0, document["standard_id"])
    if document.get("issued_on"):
        details.append(document["issued_on"])
    st.write(" · ".join(details))
    st.success("Validated pack from the library.")
    if st.button("Back to the deck being reviewed", key="back-to-deck"):
        st.session_state.pop("opened_pack", None)
        st.rerun()
    _render_source(pack)
    st.subheader("Structure")
    nodes = pack.get("nodes") or []
    if not nodes:
        st.info("No section or appendix was found in this PDF.")
    else:
        _render_nodes(nodes)
    _render_items("Definitions", pack.get("definitions") or [], None)
    st.subheader("Principles")
    principles = pack.get("principles") or []
    st.write(f"{len(principles)} accepted principles.")
    for item in principles:
        with st.container(border=True):
            st.markdown(f"**{item['identifier']}** · page {item['page']}")
            st.write(item["wording"])
            if item.get("reference"):
                st.caption(f"Reference: {item['reference']}")
            figure = item.get("figure") or {}
            encoded = figure.get("image_base64")
            if encoded:
                try:
                    st.image(base64.b64decode(encoded))
                except ValueError:
                    st.caption("The figure could not be shown.")
            st.markdown("**Accepted enriched reading**")
            st.write(item.get("enriched_reading") or "")
            for target in item.get("unresolved") or []:
                st.warning(f'Unresolved: "{target["citation"]}" is not in the deck.')


def _render_source(pack: dict) -> None:
    document = pack.get("document") or {}
    filename = document.get("filename") or "standard.pdf"
    st.subheader("Source")
    if not pack.get("source_available"):
        st.write(filename)
        return
    payload = _fetch_source(pack["id"])
    if payload is None:
        st.write(filename)
        st.error("The source document could not be downloaded.")
        return
    st.download_button(
        f"Download {filename}",
        data=payload,
        file_name=filename,
        mime="application/pdf",
        key="download-source",
    )


def _fetch_source(pack_id: str) -> bytes | None:
    try:
        response = httpx.get(
            f"{api_base.rstrip('/')}/api/library/packs/{pack_id}/source",
            timeout=30,
        )
    except httpx.HTTPError:
        return None
    if response.status_code != 200:
        return None
    return response.content


def _remember_source(uploaded) -> None:
    st.session_state["source_pdf"] = uploaded.getvalue()
    st.session_state["source_name"] = uploaded.name


def _render_library() -> None:
    st.header("Library")
    notice = st.session_state.pop("library_notice", None)
    if notice:
        st.success(notice)
    try:
        response = httpx.get(f"{api_base.rstrip('/')}/api/library/packs", timeout=5)
    except httpx.HTTPError:
        st.caption("The library is not reachable.")
        return
    if response.status_code != 200:
        st.caption("The library is not reachable.")
        return
    packs = response.json()
    if not packs:
        st.caption("No saved pack yet.")
        return
    for pack in packs:
        label = pack.get("title") or pack.get("standard_id") or "Saved pack"
        count = pack.get("principle_count", 0)
        when = str(pack.get("saved_at", "")).replace("T", " ")[:16]
        st.caption(f"{when} · {count} principles")
        if st.button(f"Open {label}", key=f"open-{pack['id']}"):
            _open_pack(pack["id"])


def _open_pack(pack_id: str) -> None:
    try:
        response = httpx.get(f"{api_base.rstrip('/')}/api/library/packs/{pack_id}", timeout=15)
    except httpx.HTTPError as exc:
        st.error(f"The backend did not respond: {exc}")
        return
    if response.status_code != 200:
        st.error(_detail(response))
        return
    st.session_state["screen"] = "prepare"
    st.session_state["opened_pack"] = response.json()
    st.rerun()


def _library_packs() -> list[dict] | None:
    try:
        response = httpx.get(f"{api_base.rstrip('/')}/api/library/packs", timeout=5)
    except httpx.HTTPError:
        return None
    if response.status_code != 200:
        return None
    return response.json()


def _render_evaluation_entry() -> None:
    st.header("Evaluation")
    if st.button("Evaluation", key="open-evaluation"):
        st.session_state["screen"] = "evaluation"
        st.session_state.pop("opened_pack", None)
        st.rerun()


def _render_evaluation() -> None:
    st.subheader("Evaluation")
    st.write(
        "Choose one saved pack and one or more documents other than the standard. "
        "The report uses the principles stored in that pack."
    )
    if st.button("Back to the deck being reviewed", key="back-from-evaluation"):
        st.session_state["screen"] = "prepare"
        st.rerun()
    packs = _library_packs()
    if packs is None:
        st.error("The library is not reachable.")
        return
    if not packs:
        st.info("Save a validated pack before evaluating a document.")
        return
    labels = {
        pack["id"]: pack.get("title") or pack.get("standard_id") or "Saved pack"
        for pack in packs
    }
    pack_id = st.selectbox(
        "Saved pack",
        options=list(labels),
        format_func=lambda item: labels[item],
        key="evaluation-pack",
    )
    documents = st.file_uploader(
        "Documents to evaluate",
        type=["pdf", "docx", "txt", "md"],
        accept_multiple_files=True,
        help="These documents are compared with the saved pack. The source standard is not evaluated.",
    )
    if st.button("Evaluate", type="primary", disabled=not documents, key="run-evaluation"):
        _run_evaluation(pack_id, documents or [])
    report = st.session_state.get("evaluation_report")
    if report:
        _render_report(report)


def _run_evaluation(pack_id: str, documents) -> None:
    files = [
        ("files", (item.name, item.getvalue(), "application/octet-stream"))
        for item in documents
    ]
    try:
        with st.spinner("Evaluating the documents against the saved pack."):
            response = httpx.post(
                f"{api_base.rstrip('/')}/api/library/packs/{pack_id}/evaluations",
                files=files,
                timeout=900,
            )
    except httpx.HTTPError as exc:
        st.error(f"The backend did not respond: {exc}")
        return
    if response.status_code != 200:
        st.error(_detail(response))
        return
    st.session_state["evaluation_report"] = response.json()
    st.rerun()


def _render_report(report: dict) -> None:
    pack = report.get("pack_title") or "Saved pack"
    if report.get("standard_id"):
        pack = f"{pack} · {report['standard_id']}"
    st.subheader("Evaluation report")
    st.write(f"Pack: {pack}")
    for document in report.get("documents") or []:
        st.subheader(document.get("filename") or "Document")
        st.write(f"Document: {document.get('filename') or 'Document'}")
        for finding in document.get("findings") or []:
            with st.container(border=True):
                st.markdown(f"**{finding['identifier']}**")
                if finding.get("addressed") and finding.get("passage"):
                    st.badge("Respected", color="green")
                    st.write(finding.get("wording") or "")
                    st.write(finding.get("how") or "")
                    st.markdown("**Passage**")
                    st.text(finding["passage"])
                else:
                    st.badge("Not addressed", color="orange")
                    st.write(finding.get("wording") or "")


with st.sidebar:
    _render_library()
    _render_evaluation_entry()

if st.session_state.get("screen") == "evaluation":
    _render_evaluation()
elif st.session_state.get("opened_pack"):
    _render_saved(st.session_state["opened_pack"])
else:
    uploaded = st.file_uploader("Deck PDF", type=["pdf"])
    if uploaded is not None:
        _remember_source(uploaded)
    read = st.button("Read the deck", type="primary", disabled=uploaded is None)

    if read and uploaded is not None:
        try:
            response = httpx.post(
                f"{api_base.rstrip('/')}/api/decks/structure",
                files={"file": (uploaded.name, uploaded.getvalue(), "application/pdf")},
                timeout=120,
            )
        except httpx.HTTPError as exc:
            st.session_state.pop("structure", None)
            st.session_state.pop("source_pdf", None)
            st.session_state.pop("source_name", None)
            _clear_review()
            st.error(f"The backend did not respond: {exc}")
        else:
            if response.status_code != 200:
                st.session_state.pop("structure", None)
                st.session_state.pop("source_pdf", None)
                st.session_state.pop("source_name", None)
                _clear_review()
                detail = response.text
                try:
                    detail = response.json().get("detail", detail)
                except ValueError:
                    pass
                st.error(str(detail))
            else:
                payload = response.json()
                st.session_state["structure"] = payload
                st.session_state.pop("opened_pack", None)
                _remember_source(uploaded)
                _clear_review()
                for item in payload.get("principles") or []:
                    st.session_state[f"note-{item['order']}"] = ""

    if "structure" in st.session_state:
        render_structure(st.session_state["structure"])
