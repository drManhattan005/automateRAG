from __future__ import annotations

import hashlib
import uuid
from pathlib import Path

import pypdfium2 as pdfium
from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import JSONResponse

from app.api.routes import _validate_file_type_and_magic
from app.api.store import SessionData, session_store
from app.chunker.docling_service import docling_service
from app.config.app_config import is_demo_mode, load_app_config
from app.models.docling_schemas import (
    DocumentChunkRequest,
    DocumentChunkResponse,
    InspectResponse,
)
from app.models.schemas import ParseResult, SourceFormat
from app.parsers.base import ParseError

docling_router = APIRouter()


def _count_pages_fast(file_path: Path, fmt: SourceFormat) -> int:
    """Count pages using pypdfium2 for PDFs (never calls Docling)."""
    if fmt != "pdf":
        return 1
    try:
        pdf = pdfium.PdfDocument(str(file_path))
        try:
            return max(1, len(pdf))
        finally:
            pdf.close()
    except Exception as exc:
        raise ParseError("corrupt_file", f"Could not inspect PDF pages: {exc}") from exc


@docling_router.get("/health/ready")
def health_ready() -> JSONResponse:
    if docling_service.is_ready:
        return JSONResponse(status_code=200, content={"status": "ready"})
    return JSONResponse(status_code=503, content={"status": "warming_up"})


@docling_router.post("/documents/inspect", response_model=InspectResponse)
async def inspect_document(file: UploadFile = File(...)) -> InspectResponse:
    cfg = load_app_config()
    demo_mode = is_demo_mode()
    filename = file.filename or "uploaded_file"
    raw_bytes = await file.read()

    if not raw_bytes:
        raise ParseError("empty_document", "The uploaded file is empty.")

    if demo_mode:
        max_bytes = cfg.ingestion.demo.max_file_mb * 1024 * 1024
        if len(raw_bytes) > max_bytes:
            raise ParseError(
                "file_too_large",
                f"File size ({len(raw_bytes) / (1024 * 1024):.1f} MB) exceeds demo limit of {cfg.ingestion.demo.max_file_mb} MB.",
            )

    fmt = _validate_file_type_and_magic(filename, file.content_type, raw_bytes)
    doc_id = f"{hashlib.sha256(raw_bytes).hexdigest()[:12]}-{uuid.uuid4().hex[:6]}"
    sdir = session_store.create_session_dir(doc_id)
    file_path = sdir / Path(filename).name
    file_path.write_bytes(raw_bytes)

    page_count = _count_pages_fast(file_path, fmt)

    session_store.put(
        SessionData(
            session_id=doc_id,
            doc_id=hashlib.sha256(raw_bytes).hexdigest()[:12],
            filename=Path(filename).name,
            source_format=fmt,
            pages=page_count,
            parse_result=ParseResult(blocks=[], doc_info={"pages": page_count}),
            dir_path=sdir,
        )
    )

    return InspectResponse(
        doc_id=doc_id,
        page_count=page_count,
        file_size=len(raw_bytes),
        filename=Path(filename).name,
    )


@docling_router.post("/documents/chunk", response_model=DocumentChunkResponse)
async def chunk_document_endpoint(req: DocumentChunkRequest) -> DocumentChunkResponse:
    session = session_store.get(req.doc_id)
    if session is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "session_not_found", "detail": "Document session not found or expired."},
        )

    cfg = load_app_config()
    demo_mode = is_demo_mode()
    page_count = session.pages or 1

    if demo_mode:
        if req.page_start is None or req.page_end is None:
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "invalid_page_range",
                    "detail": "page_start and page_end are required in demo mode.",
                },
            )
        if not (1 <= req.page_start <= req.page_end <= page_count):
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "invalid_page_range",
                    "detail": f"Page range must satisfy 1 <= page_start <= page_end <= {page_count}.",
                },
            )
        selected_pages = req.page_end - req.page_start + 1
        if selected_pages > cfg.ingestion.demo.max_pages:
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "page_limit_exceeded",
                    "detail": f"Demo mode allows at most {cfg.ingestion.demo.max_pages} contiguous pages (selected {selected_pages}).",
                },
            )
        page_start, page_end = req.page_start, req.page_end
    else:
        page_start = req.page_start if req.page_start is not None else 1
        page_end = req.page_end if req.page_end is not None else page_count
        if not (1 <= page_start <= page_end <= page_count):
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "invalid_page_range",
                    "detail": f"Page range must satisfy 1 <= page_start <= page_end <= {page_count}.",
                },
            )

    file_path = session.dir_path / session.filename
    return await docling_service.process_document(
        file_path=file_path,
        file_hash=session.doc_id,
        doc_id=req.doc_id,
        filename=session.filename,
        source_format=session.source_format,
        page_start=page_start,
        page_end=page_end,
        page_count=page_count,
        cfg=cfg,
        demo_mode=demo_mode,
    )
