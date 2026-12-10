from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field

EMBEDDER_TOKENIZER_MAP: dict[str, str] = {
    "BAAI/bge-small-en-v1.5": "BAAI/bge-small-en-v1.5",
    "BAAI/bge-base-en-v1.5": "BAAI/bge-base-en-v1.5",
    "BAAI/bge-large-en-v1.5": "BAAI/bge-large-en-v1.5",
    "sentence-transformers/all-MiniLM-L6-v2": "sentence-transformers/all-MiniLM-L6-v2",
    "intfloat/e5-small-v2": "intfloat/e5-small-v2",
}


class EmbedderConfig(BaseModel):
    id: str = "BAAI/bge-small-en-v1.5"
    max_tokens: int = 512


class DoclingConfig(BaseModel):
    do_ocr: bool = False
    do_table_structure: bool = True
    table_mode: Literal["fast", "accurate"] = "fast"
    num_threads: int = Field(default=4, ge=1, le=32)
    timeout_s: int = Field(default=60, ge=1, le=3600)


class DemoConfig(BaseModel):
    max_pages: int = Field(default=5, ge=1, le=50)
    max_file_mb: int = Field(default=10, ge=1, le=100)


class ChunkingConfig(BaseModel):
    max_tokens: int | None = None
    merge_peers: bool = True
    repeat_table_header: bool = True


class IngestionConfig(BaseModel):
    parser: Literal["auto", "docling", "rules"] = "auto"
    docling: DoclingConfig = Field(default_factory=DoclingConfig)
    demo: DemoConfig = Field(default_factory=DemoConfig)
    chunking: ChunkingConfig = Field(default_factory=ChunkingConfig)


class AppConfig(BaseModel):
    embedder: EmbedderConfig = Field(default_factory=EmbedderConfig)
    ingestion: IngestionConfig = Field(default_factory=IngestionConfig)

    def resolved_max_tokens(self) -> int:
        if self.ingestion.chunking.max_tokens is not None:
            return self.ingestion.chunking.max_tokens
        return max(32, int(self.embedder.max_tokens * 0.85))

    def resolved_timeout_s(self, demo_mode: bool) -> int:
        if demo_mode:
            return self.ingestion.docling.timeout_s
        return max(600, self.ingestion.docling.timeout_s)

    def resolved_hf_tokenizer_id(self) -> str:
        if self.embedder.id not in EMBEDDER_TOKENIZER_MAP:
            raise ValueError(
                f"Embedder '{self.embedder.id}' is not mapped in EMBEDDER_TOKENIZER_MAP. "
                f"Supported: {sorted(EMBEDDER_TOKENIZER_MAP.keys())}"
            )
        return EMBEDDER_TOKENIZER_MAP[self.embedder.id]

    def config_hash(self) -> str:
        payload = json.dumps(self.model_dump(), sort_keys=True)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:12]


def is_demo_mode() -> bool:
    return os.getenv("DEMO_MODE", "true").strip().lower() in ("1", "true", "yes", "on")


def load_app_config(path: Path | None = None) -> AppConfig:
    cfg_path = path or Path(__file__).resolve().parent.parent.parent / "config.yaml"
    if not cfg_path.exists():
        return AppConfig()
    raw = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
    return AppConfig.model_validate(raw)
