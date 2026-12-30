from uuid import UUID
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Document(BaseModel):
    id: UUID
    filename: str
    page_count: int
    chunk_count: int
    chunk_size: int
    extraction_issues: list[dict] = Field(default_factory=list)


AnswerMode = Literal["grounded", "strict"]


class Question(BaseModel):
    question: str = Field(max_length=1000, min_length=1)
    additional_document_ids: list[UUID] = Field(default_factory=list, max_length=3)
    mode: AnswerMode = "grounded"


class Source(BaseModel):
    id: int
    page: int
    excerpt: str
    section: str = ""
    kind: str = "text"
    document_id: UUID | None = None
    document_name: str | None = None


class EvidenceQuote(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    source_id: int = Field(ge=1)
    quote: str = Field(min_length=1, max_length=4000)


class EvidenceSelection(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    quotes: list[EvidenceQuote] = Field(max_length=12)


class GroundedClaim(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    kind: Literal["statement", "inference", "conflict", "calculation"]
    text: str = Field(min_length=1, max_length=1200)
    evidence: list[EvidenceQuote] = Field(min_length=1, max_length=6)
    expression: str = Field(default="", max_length=120)


class GroundedSelection(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    claims: list[GroundedClaim] = Field(max_length=12)


class EvidenceReview(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    approved: list[int] = Field(max_length=12)


class Coverage(BaseModel):
    scope: str
    pages_reviewed: int
    pages_indexed: int
    pages_total: int
    requested_pages: list[int] = Field(default_factory=list)
    reviewed_pages: list[int] = Field(default_factory=list)
    missing_requested_pages: list[int] = Field(default_factory=list)
    sections_reviewed: int = 0
    sections_indexed: int = 0
    context_tokens_estimated: int = 0
    extraction_issue_pages: list[int] = Field(default_factory=list)
    all_requested_text_reviewed: bool = False
    documents: list[dict] = Field(default_factory=list)


class Answer(BaseModel):
    answer: str
    sources: list[Source]
    coverage: Coverage
    conflicting_source_ids: list[int] = Field(default_factory=list)
    performance: dict = Field(default_factory=dict)
    evidence_quotes: list[EvidenceQuote] = Field(default_factory=list)
    mode: AnswerMode = "grounded"
