from __future__ import annotations

import hashlib
import json
import uuid
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, File, HTTPException, Query, UploadFile
from fastapi.responses import Response

from app.api.store import SessionData, session_store
from app.chunker.engine import chunk_document
from app.chunker.presets import PRESETS
from app.config.settings import get_settings
from app.models.schemas import (
    ChunkRequest,
    ChunkResponse,
    PresetInfo,
    SourceFormat,
    UploadResponse,
)
from app.parsers.base import ParseError
from app.parsers.docx_parser import parse_docx
from app.parsers.markdown_parser import parse_markdown
from app.parsers.pdf_parser import parse_pdf

router = APIRouter(prefix="/api")

_ALLOWED_EXTENSIONS: dict[str, SourceFormat] = {
    ".pdf": "pdf",
    ".docx": "docx",
    ".md": "markdown",
    ".markdown": "markdown",
}

_ALLOWED_MIMES: dict[SourceFormat, set[str]] = {
    "pdf": {"application/pdf", "application/x-pdf", "application/octet-stream", ""},
    "docx": {
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "application/zip",
        "application/octet-stream",
        "",
    },
    "markdown": {
        "text/markdown",
        "text/x-markdown",
        "text/plain",
        "application/octet-stream",
        "",
    },
}


def _validate_file_type_and_magic(
    filename: str, content_type: str | None, raw_bytes: bytes
) -> SourceFormat:
    ext = Path(filename).suffix.lower()
    if ext not in _ALLOWED_EXTENSIONS:
        raise ParseError(
            "unsupported_format",
            f"Unsupported file extension '{ext or 'none'}'. Supported formats: .pdf, .md, .docx.",
        )
    fmt = _ALLOWED_EXTENSIONS[ext]
    mime = (content_type or "").split(";")[0].strip().lower()
    if mime not in _ALLOWED_MIMES[fmt]:
        raise ParseError(
            "mime_mismatch",
            f"MIME type '{mime}' does not match file extension '{ext}'.",
        )

    if fmt == "pdf" and not raw_bytes.lstrip().startswith(b"%PDF"):
        raise ParseError(
            "mime_mismatch",
            "File has .pdf extension but does not have a valid PDF header.",
        )
    if fmt == "docx" and not raw_bytes.startswith(b"PK\x03\x04"):
        raise ParseError(
            "mime_mismatch",
            "File has .docx extension but does not have a valid DOCX/ZIP header.",
        )
    if fmt == "markdown" and b"\x00" in raw_bytes:
        raise ParseError(
            "mime_mismatch",
            "File has .md extension but appears to contain binary data.",
        )
    return fmt


@router.get("/health")
def health_check() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/presets", response_model=list[PresetInfo])
def list_presets() -> list[PresetInfo]:
    return list(PRESETS.values())


@router.post("/upload", response_model=UploadResponse)
async def upload_document(file: UploadFile = File(...)) -> UploadResponse:
    settings = get_settings()
    filename = file.filename or "uploaded_file"
    raw_bytes = await file.read()

    if not raw_bytes:
        raise ParseError("empty_document", "The uploaded file is empty.")

    max_bytes = settings.MAX_UPLOAD_MB * 1024 * 1024
    if len(raw_bytes) > max_bytes:
        raise ParseError(
            "file_too_large",
            f"File size ({len(raw_bytes) / (1024 * 1024):.1f} MB) exceeds limit of {settings.MAX_UPLOAD_MB} MB.",
        )

    fmt = _validate_file_type_and_magic(filename, file.content_type, raw_bytes)
    session_id = uuid.uuid4().hex[:16]
    doc_id = hashlib.sha256(raw_bytes).hexdigest()[:12]
    sdir = session_store.create_session_dir(session_id)
    file_path = sdir / Path(filename).name
    file_path.write_bytes(raw_bytes)

    if fmt == "pdf":
        parse_result = parse_pdf(file_path, max_pages=settings.MAX_PAGES)
    elif fmt == "docx":
        parse_result = parse_docx(file_path)
    else:
        parse_result = parse_markdown(file_path)

    pages = parse_result.doc_info.get("pages")
    session_store.put(
        SessionData(
            session_id=session_id,
            doc_id=doc_id,
            filename=Path(filename).name,
            source_format=fmt,
            pages=pages,
            parse_result=parse_result,
            dir_path=sdir,
        )
    )

    return UploadResponse(
        session_id=session_id,
        filename=Path(filename).name,
        format=fmt,
        pages=pages,
        outline=parse_result.outline,
        warnings=parse_result.warnings,
    )


@router.post("/chunk", response_model=ChunkResponse)
def run_chunking(req: ChunkRequest) -> ChunkResponse:
    session = session_store.get(req.session_id)
    if session is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "session_not_found", "detail": "Session not found or expired. Please re-upload."},
        )

    response = chunk_document(
        parse_result=session.parse_result,
        req=req,
        doc_id=session.doc_id,
        source_filename=session.filename,
        source_format=session.source_format,
    )
    session.chunk_response = response
    return response


@router.get("/download/{session_id}")
def download_chunks(
    session_id: str,
    format: Literal["json", "jsonl"] = Query("json"),
) -> Response:
    session = session_store.get(session_id)
    if session is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "session_not_found", "detail": "Session not found or expired."},
        )
    if session.chunk_response is None:
        raise HTTPException(
            status_code=400,
            detail={"code": "not_chunked", "detail": "No chunking results available for this session yet."},
        )

    chunks_dicts = [c.model_dump() for c in session.chunk_response.chunks]
    if format == "jsonl":
        content = "\n".join(json.dumps(item, ensure_ascii=False) for item in chunks_dicts)
        return Response(
            content=content,
            media_type="application/x-ndjson",
            headers={"Content-Disposition": 'attachment; filename="chunks.jsonl"'},
        )

    content = json.dumps(chunks_dicts, indent=2, ensure_ascii=False)
    return Response(
        content=content,
        media_type="application/json",
        headers={"Content-Disposition": 'attachment; filename="chunks.json"'},
    )
