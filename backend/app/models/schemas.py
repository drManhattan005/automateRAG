from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

DocType = Literal["catalogue", "policy", "api_docs"]
SourceFormat = Literal["pdf", "docx", "markdown"]
BlockType = Literal["heading", "paragraph", "table", "list", "code", "quote"]


class ChunkRequest(BaseModel):
    """Strict user-supplied chunking configuration. No silent defaults."""

    model_config = ConfigDict(strict=True)

    session_id: str = Field(..., min_length=1, description="Upload session identifier")
    doc_type: DocType = Field(..., description="Explicitly selected document type")
    max_tokens: int = Field(
        ...,
        ge=50,
        le=2000,
        description="Maximum tokens per chunk (50-2000)",
    )
    overlap_enabled: bool = Field(..., description="Whether overlap between split chunks is enabled")
    overlap_tokens: int | None = Field(
        default=None,
        description="Overlap tokens when overlap_enabled is true; must be 0 or omitted when false",
    )

    @field_validator("session_id")
    @classmethod
    def validate_session_id(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("session_id must not be empty")
        return stripped

    @model_validator(mode="after")
    def validate_overlap(self) -> ChunkRequest:
        if not self.overlap_enabled:
            if self.overlap_tokens not in (None, 0):
                raise ValueError(
                    "overlap_tokens must be omitted or 0 when overlap_enabled is false"
                )
            self.overlap_tokens = 0
            return self

        max_allowed = self.max_tokens // 2
        if self.overlap_tokens is None or self.overlap_tokens < 1 or self.overlap_tokens > max_allowed:
            raise ValueError(
                f"overlap_tokens must be between 1 and {max_allowed} "
                f"(50% of max_tokens={self.max_tokens}) when overlap_enabled is true"
            )
        return self


class SourceInfo(BaseModel):
    """Origin metadata for a parsed Block."""

    format: SourceFormat
    page: int | None = None
    bbox: tuple[float, float, float, float] | None = None
    style_name: str | None = None


class Block(BaseModel):
    """Unified internal representation emitted by all format parsers."""

    type: BlockType
    text: str
    level: int | None = None
    page: int | None = None
    rows: list[list[str]] | None = None
    has_header: bool = False
    ordered: bool | None = None
    items: list[str] | None = None
    lang: str | None = None
    source: SourceInfo
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)


class OutlineItem(BaseModel):
    """Heading entry in the document outline."""

    level: int = Field(..., ge=1, le=4)
    text: str
    page: int | None = None
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)


class ParseWarning(BaseModel):
    """Structured diagnostic warning produced during parsing."""

    code: str
    message: str
    count: int | None = None
    page: int | None = None


class ParseResult(BaseModel):
    """Output of any format parser."""

    blocks: list[Block]
    outline: list[OutlineItem] = Field(default_factory=list)
    warnings: list[ParseWarning] = Field(default_factory=list)
    diagnostics: dict[str, Any] = Field(default_factory=dict)
    doc_info: dict[str, Any] = Field(default_factory=dict)


class Chunk(BaseModel):
    """Final chunk produced by the chunking engine."""

    text: str
    text_for_embedding: str
    token_count: int
    oversize: bool = False
    split_forced: bool = False
    merged_sections: bool = False
    table: list[list[str]] | None = None

    # Common metadata
    doc_id: str
    chunk_id: str
    doc_type: DocType
    source_filename: str
    source_format: SourceFormat
    heading_path: list[str]
    heading_level: int
    page_start: int | None = None
    page_end: int | None = None
    block_types: list[str]
    char_count: int
    overlap_tokens_actual: int = 0
    chunk_index: int
    prev_chunk_id: str | None = None
    next_chunk_id: str | None = None
    doc_title: str | None = None
    parse_warnings: list[str] = Field(default_factory=list)

    # Echoed user settings
    max_tokens: int
    overlap_enabled: bool
    overlap_tokens: int

    # Preset-specific extracted fields
    extra: dict[str, Any] = Field(default_factory=dict)


class UploadResponse(BaseModel):
    """Response from POST /api/upload. Contains NO doc_type suggestion."""

    session_id: str
    filename: str
    format: SourceFormat
    pages: int | None = None
    outline: list[OutlineItem] = Field(default_factory=list)
    warnings: list[ParseWarning] = Field(default_factory=list)


class PresetInfo(BaseModel):
    """Public preset metadata returned by GET /api/presets."""

    name: DocType
    label: str
    description: str
    unit: str
    recommended_max_tokens: int
    recommended_overlap_tokens: int
    min_tokens: int
    table_mode: str
    keep_code_whole: bool
    extractors: list[str]
    note: str | None = None


class ChunkStats(BaseModel):
    """Summary statistics for a chunking run."""

    chunk_count: int
    avg_tokens: float
    min_tokens: int
    max_tokens: int
    p95_tokens: int
    oversize_count: int
    split_forced_count: int
    chunks_with_overlap: int
    extractor_coverage: dict[str, float] = Field(default_factory=dict)


class ChunkDiagnostics(BaseModel):
    """Engine-level diagnostic counters."""

    dropped_duplicates: int = 0
    merged_small_chunks: int = 0
    forced_splits: int = 0
    oversize_blocks: int = 0
    overlap_skipped_boundaries: int = 0
    heading_path_tokens_max: int = 0


class ChunkResponse(BaseModel):
    """Response from POST /api/chunk."""

    stats: ChunkStats
    chunks: list[Chunk]
    diagnostics: ChunkDiagnostics
    settings_used: ChunkRequest


class ErrorResponse(BaseModel):
    """Standard API error payload."""

    code: str
    detail: str
