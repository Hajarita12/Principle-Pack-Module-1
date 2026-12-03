from typing import Literal

from pydantic import BaseModel, Field


NodeKind = Literal["front_matter", "section", "subsection", "appendix"]


class DocumentInfo(BaseModel):
    filename: str
    title: str | None = None
    standard_id: str | None = None
    issued_on: str | None = None
    page_count: int = Field(ge=0)


class StructureNode(BaseModel):
    order: int = Field(ge=1)
    kind: NodeKind
    identifier: str | None = None
    title: str
    start_page: int = Field(ge=1)
    end_page: int = Field(ge=1)
    parent_identifier: str | None = None


ItemKind = Literal["definition", "principle"]


class SourceItem(BaseModel):
    order: int = Field(ge=1)
    kind: ItemKind
    identifier: str
    concept: str | None = None
    wording: str
    reference: str | None = None
    page: int = Field(ge=1)


TargetKind = Literal[
    "definition",
    "principle",
    "section",
    "subsection",
    "appendix",
    "document",
]


class SourcedSentence(BaseModel):
    """A sentence copied from the deck because the principle names its source."""

    citation: str
    kind: TargetKind
    identifier: str | None = None
    title: str
    page: int = Field(ge=1)
    sentence: str


class UnresolvedTarget(BaseModel):
    """A name in the principle whose target is not in the deck."""

    citation: str
    kind: TargetKind


class FigureView(BaseModel):
    """The figure that is a principle's body, kept beside its wording."""

    media_type: str = "image/png"
    image_base64: str


class EnrichedReading(BaseModel):
    order: int = Field(ge=1)
    identifier: str
    page: int = Field(ge=1)
    wording: str
    paragraph: str
    sentences: list[SourcedSentence] = Field(default_factory=list)
    unresolved: list[UnresolvedTarget] = Field(default_factory=list)
    figure: FigureView | None = None
    interpretation: str | None = None


class RevisionRequest(BaseModel):
    text: str
    note: str


class RevisionResult(BaseModel):
    text: str


class DeckStructure(BaseModel):
    document: DocumentInfo
    nodes: list[StructureNode]
    definitions: list[SourceItem] = Field(default_factory=list)
    principles: list[SourceItem] = Field(default_factory=list)
    readings: list[EnrichedReading] = Field(default_factory=list)


class PackDraft(BaseModel):
    """A reviewed deck, saved only when every principle is accepted."""

    document: DocumentInfo
    nodes: list[StructureNode]
    definitions: list[SourceItem] = Field(default_factory=list)
    principles: list[SourceItem]
    readings: list[EnrichedReading] = Field(default_factory=list)
    decisions: dict[str, str]
    revised: dict[str, str] = Field(default_factory=dict)
    source_pdf_base64: str | None = None


class StoredPrinciple(BaseModel):
    order: int = Field(ge=1)
    identifier: str
    wording: str
    reference: str | None = None
    page: int = Field(ge=1)
    enriched_reading: str
    unresolved: list[UnresolvedTarget] = Field(default_factory=list)
    figure: FigureView | None = None


class SavedPack(BaseModel):
    id: str
    saved_at: str
    document: DocumentInfo
    nodes: list[StructureNode]
    definitions: list[SourceItem]
    principles: list[StoredPrinciple]
    source_available: bool = False


class PackSummary(BaseModel):
    id: str
    saved_at: str
    title: str
    standard_id: str | None = None
    principle_count: int = Field(ge=0)


class PrincipleFinding(BaseModel):
    """One saved principle judged against one document."""

    order: int = Field(ge=1)
    identifier: str
    wording: str
    addressed: bool
    how: str | None = None
    passage: str | None = None


class DocumentEvaluation(BaseModel):
    filename: str
    findings: list[PrincipleFinding]


class EvaluationReport(BaseModel):
    """A report that names the document and the saved pack it was judged against."""

    pack_id: str
    pack_title: str
    standard_id: str | None = None
    documents: list[DocumentEvaluation]
