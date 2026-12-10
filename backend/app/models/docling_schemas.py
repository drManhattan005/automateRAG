from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from app.models.schemas import ParseWarning


class DoclingChunk(BaseModel):
    """Flat chunk schema populated only from Docling (or rules fallback) + request."""

    id: str
    doc_id: str
    chunk_index: int
    display_text: str
    embed_text: str
    headings: list[str] = Field(default_factory=list)
    page_numbers: list[int] = Field(default_factory=list)
    source_range: list[int]
    parser: Literal["docling", "rules"]


class InspectResponse(BaseModel):
    """Response from POST /documents/inspect."""

    doc_id: str
    page_count: int
    file_size: int
    filename: str


class DocumentChunkRequest(BaseModel):
    """Request body for POST /documents/chunk."""

    doc_id: str = Field(..., min_length=1)
    page_start: int | None = Field(default=None, ge=1)
    page_end: int | None = Field(default=None, ge=1)


class EvalStats(BaseModel):
    """Additive evaluation stats for chunking output."""

    chunk_count: int
    token_p50: int
    token_p95: int
    chunks_over_max_tokens: int
    pct_with_page_numbers: float
    pct_with_headings: float


class DocumentChunkResponse(BaseModel):
    """Response from POST /documents/chunk."""

    chunks: list[DoclingChunk]
    stats: EvalStats
    warnings: list[ParseWarning] = Field(default_factory=list)
