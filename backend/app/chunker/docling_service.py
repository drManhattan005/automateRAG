from __future__ import annotations

import asyncio
import logging
import math
import os
import tempfile
import time
from collections import OrderedDict
from pathlib import Path
from typing import Any

from fastapi import HTTPException

from app.chunker.engine import chunk_document
from app.chunker.tokenizer import count_tokens
from app.config.app_config import AppConfig
from app.models.docling_schemas import (
    DoclingChunk,
    DocumentChunkResponse,
    EvalStats,
)
from app.models.schemas import ChunkRequest, ParseWarning, SourceFormat
from app.parsers.base import ParseError
from app.parsers.docx_parser import parse_docx
from app.parsers.markdown_parser import parse_markdown
from app.parsers.pdf_parser import parse_pdf

logger = logging.getLogger(__name__)


class DoclingService:
    """Singleton manager for Docling DocumentConverter, warm-up, concurrency, cache, and fallback."""

    def __init__(self, max_cache_entries: int = 20, max_queue: int = 3) -> None:
        self._converter: Any = None
        self._tokenizer: Any = None
        self._ready: bool = False
        self._max_cache_entries = max_cache_entries
        self._cache: OrderedDict[tuple[str, int, int, str], DocumentChunkResponse] = OrderedDict()
        self._semaphore = asyncio.Semaphore(1)
        self._waiting = 0
        self._max_queue = max_queue

    @property
    def is_ready(self) -> bool:
        return self._ready

    def _build_converter(self, cfg: AppConfig) -> Any:
        os.environ["OMP_NUM_THREADS"] = str(cfg.ingestion.docling.num_threads)
        from docling.datamodel.accelerator_options import AcceleratorDevice, AcceleratorOptions
        from docling.datamodel.base_models import InputFormat
        from docling.datamodel.pipeline_options import (
            PdfPipelineOptions,
            TableFormerMode,
            TesseractOcrOptions,
        )
        from docling.document_converter import DocumentConverter, PdfFormatOption

        accel_opts = AcceleratorOptions(
            num_threads=cfg.ingestion.docling.num_threads,
            device=AcceleratorDevice.CPU,
        )
        pdf_opts = PdfPipelineOptions(
            do_ocr=cfg.ingestion.docling.do_ocr,
            do_table_structure=cfg.ingestion.docling.do_table_structure,
            accelerator_options=accel_opts,
        )
        if cfg.ingestion.docling.do_ocr:
            pdf_opts.ocr_options = TesseractOcrOptions()
        pdf_opts.table_structure_options.mode = (
            TableFormerMode.ACCURATE
            if cfg.ingestion.docling.table_mode == "accurate"
            else TableFormerMode.FAST
        )

        return DocumentConverter(
            format_options={
                InputFormat.PDF: PdfFormatOption(pipeline_options=pdf_opts),
            }
        )

    def _build_tokenizer(self, cfg: AppConfig) -> Any:
        from docling_core.transforms.chunker.tokenizer.huggingface import HuggingFaceTokenizer
        from transformers import AutoTokenizer

        hf_id = cfg.resolved_hf_tokenizer_id()
        max_tokens = cfg.resolved_max_tokens()
        hf_tok = AutoTokenizer.from_pretrained(hf_id)
        return HuggingFaceTokenizer(tokenizer=hf_tok, max_tokens=max_tokens)

    def warmup(self, cfg: AppConfig) -> None:
        """Build DocumentConverter singleton and warm it up on a tiny 1-page PDF."""
        try:
            self._converter = self._build_converter(cfg)
            self._tokenizer = self._build_tokenizer(cfg)

            from reportlab.lib.pagesizes import letter
            from reportlab.pdfgen import canvas

            with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
                tmp_path = Path(tmp.name)
            try:
                c = canvas.Canvas(str(tmp_path), pagesize=letter)
                c.drawString(72, 720, "Docling warmup page.")
                c.showPage()
                c.save()
                self._converter.convert(str(tmp_path), page_range=(1, 1))
            finally:
                tmp_path.unlink(missing_ok=True)
        except Exception as exc:
            logger.warning("Docling warmup encountered an error (will still mark ready): %s", exc)
        finally:
            self._ready = True

    def _convert_and_chunk_sync(
        self,
        file_path: Path,
        doc_id: str,
        page_start: int,
        page_end: int,
        cfg: AppConfig,
    ) -> list[DoclingChunk]:
        from docling.chunking import HybridChunker

        if self._converter is None:
            self._converter = self._build_converter(cfg)
        if self._tokenizer is None:
            self._tokenizer = self._build_tokenizer(cfg)

        conv_res = self._converter.convert(str(file_path), page_range=(page_start, page_end))
        dl_doc = conv_res.document

        chunker = HybridChunker(
            tokenizer=self._tokenizer,
            merge_peers=cfg.ingestion.chunking.merge_peers,
            repeat_table_header=cfg.ingestion.chunking.repeat_table_header,
        )
        raw_chunks = list(chunker.chunk(dl_doc=dl_doc))
        if not raw_chunks:
            return []

        # Collect raw page numbers to check if Docling returned relative or absolute pages
        all_raw_pages: list[int] = []
        chunk_raw_pages: list[list[int]] = []
        for ch in raw_chunks:
            pages_set: set[int] = set()
            meta = getattr(ch, "meta", None)
            doc_items = getattr(meta, "doc_items", None) or []
            for item in doc_items:
                for prov in getattr(item, "prov", None) or []:
                    pno = getattr(prov, "page_no", None)
                    if isinstance(pno, int):
                        pages_set.add(pno)
                        all_raw_pages.append(pno)
            chunk_raw_pages.append(sorted(pages_set))

        offset = 0
        if all_raw_pages and min(all_raw_pages) < page_start:
            offset = page_start - 1

        out: list[DoclingChunk] = []
        for idx, ch in enumerate(raw_chunks):
            meta = getattr(ch, "meta", None)
            headings = list(getattr(meta, "headings", None) or [])
            page_nums = sorted({p + offset for p in chunk_raw_pages[idx]})
            out.append(
                DoclingChunk(
                    id=f"{doc_id}-{idx:04d}",
                    doc_id=doc_id,
                    chunk_index=idx,
                    display_text=ch.text,
                    embed_text=chunker.contextualize(chunk=ch),
                    headings=headings,
                    page_numbers=page_nums,
                    source_range=[page_start, page_end],
                    parser="docling",
                )
            )
        return out

    def _run_rules_fallback(
        self,
        file_path: Path,
        doc_id: str,
        filename: str,
        source_format: SourceFormat,
        page_start: int,
        page_end: int,
        cfg: AppConfig,
    ) -> list[DoclingChunk]:
        if source_format == "pdf":
            pr = parse_pdf(file_path, max_pages=max(page_end, 50))
            pr.blocks = [
                b for b in pr.blocks if b.page is None or (page_start <= b.page <= page_end)
            ]
        elif source_format == "docx":
            pr = parse_docx(file_path)
        else:
            pr = parse_markdown(file_path)

        if not pr.blocks:
            return []

        req = ChunkRequest(
            session_id=doc_id,
            doc_type="policy",
            max_tokens=min(2000, max(50, cfg.resolved_max_tokens())),
            overlap_enabled=False,
            overlap_tokens=0,
        )
        res = chunk_document(pr, req, doc_id=doc_id, source_filename=filename, source_format=source_format)
        out: list[DoclingChunk] = []
        for idx, ch in enumerate(res.chunks):
            pages = []
            if ch.page_start is not None:
                end_p = ch.page_end if ch.page_end is not None else ch.page_start
                pages = list(range(ch.page_start, end_p + 1))
            out.append(
                DoclingChunk(
                    id=f"{doc_id}-{idx:04d}",
                    doc_id=doc_id,
                    chunk_index=idx,
                    display_text=ch.text,
                    embed_text=ch.text_for_embedding,
                    headings=list(ch.heading_path),
                    page_numbers=pages,
                    source_range=[page_start, page_end],
                    parser="rules",
                )
            )
        return out

    def _compute_eval_stats(self, chunks: list[DoclingChunk], max_tokens: int) -> EvalStats:
        if not chunks:
            return EvalStats(
                chunk_count=0,
                token_p50=0,
                token_p95=0,
                chunks_over_max_tokens=0,
                pct_with_page_numbers=0.0,
                pct_with_headings=0.0,
            )
        toks = sorted(count_tokens(c.embed_text) for c in chunks)
        n = len(toks)
        p50 = toks[n // 2]
        p95 = toks[min(n - 1, int(math.ceil(0.95 * n)) - 1)]
        over_max = sum(1 for t in toks if t > max_tokens)
        with_pages = sum(1 for c in chunks if len(c.page_numbers) > 0)
        with_headings = sum(1 for c in chunks if len(c.headings) > 0)
        return EvalStats(
            chunk_count=n,
            token_p50=p50,
            token_p95=p95,
            chunks_over_max_tokens=over_max,
            pct_with_page_numbers=round(with_pages / n * 100.0, 1),
            pct_with_headings=round(with_headings / n * 100.0, 1),
        )

    async def process_document(
        self,
        file_path: Path,
        file_hash: str,
        doc_id: str,
        filename: str,
        source_format: SourceFormat,
        page_start: int,
        page_end: int,
        page_count: int,
        cfg: AppConfig,
        demo_mode: bool,
    ) -> DocumentChunkResponse:
        cache_key = (file_hash, page_start, page_end, cfg.config_hash())
        if cache_key in self._cache:
            self._cache.move_to_end(cache_key)
            return self._cache[cache_key]

        use_docling = (
            cfg.ingestion.parser == "docling"
            or (cfg.ingestion.parser == "auto" and source_format in ("pdf", "docx"))
        )

        warnings: list[ParseWarning] = []
        chunks: list[DoclingChunk] = []

        if use_docling:
            if self._waiting >= self._max_queue:
                raise HTTPException(
                    status_code=429,
                    detail={
                        "code": "too_many_requests",
                        "detail": "Conversion queue is full. Please retry in a few seconds.",
                    },
                )
            self._waiting += 1
            start_t = time.monotonic()
            fallback_reason: str | None = None
            try:
                async with self._semaphore:
                    self._waiting -= 1
                    timeout_s = cfg.resolved_timeout_s(demo_mode)
                    try:
                        chunks = await asyncio.wait_for(
                            asyncio.to_thread(
                                self._convert_and_chunk_sync,
                                file_path,
                                doc_id,
                                page_start,
                                page_end,
                                cfg,
                            ),
                            timeout=timeout_s,
                        )
                        if not chunks:
                            fallback_reason = "empty"
                    except TimeoutError:
                        fallback_reason = "timeout"
                    except Exception as exc:
                        logger.warning("Docling conversion failed: %s", exc)
                        fallback_reason = "error"
            except BaseException:
                if self._waiting > 0:
                    self._waiting -= 1
                raise

            if fallback_reason is not None:
                elapsed = round(time.monotonic() - start_t, 2)
                logger.warning(
                    "Docling fallback triggered: doc_id=%s range=%s-%s reason=%s elapsed=%.2fs",
                    doc_id,
                    page_start,
                    page_end,
                    fallback_reason,
                    elapsed,
                )
                warnings.append(
                    ParseWarning(
                        code="docling_failed",
                        message=(
                            f"Docling couldn't process this document (reason: {fallback_reason}). "
                            "Showing basic chunking instead: headings, tables and page structure may be missing."
                        ),
                    )
                )
                try:
                    chunks = self._run_rules_fallback(
                        file_path, doc_id, filename, source_format, page_start, page_end, cfg
                    )
                except ParseError as exc:
                    if exc.code in ("scanned_pdf", "empty_document"):
                        raise HTTPException(
                            status_code=422,
                            detail={
                                "code": "no_extractable_text",
                                "detail": "No extractable text found. This looks like a scanned document, and OCR is disabled in this demo.",
                            },
                        ) from exc
                    raise
        else:
            try:
                chunks = self._run_rules_fallback(
                    file_path, doc_id, filename, source_format, page_start, page_end, cfg
                )
            except ParseError as exc:
                if exc.code in ("scanned_pdf", "empty_document"):
                    raise HTTPException(
                        status_code=422,
                        detail={
                            "code": "no_extractable_text",
                            "detail": "No extractable text found. This looks like a scanned document, and OCR is disabled in this demo.",
                        },
                    ) from exc
                raise

        if not chunks:
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "no_extractable_text",
                    "detail": "No extractable text found. This looks like a scanned document, and OCR is disabled in this demo.",
                },
            )

        if demo_mode and page_count > (page_end - page_start + 1):
            warnings.append(
                ParseWarning(
                    code="demo_heading_context_limited",
                    message=(
                        "Heading context is limited to the selected pages; "
                        "full-document chunking in the bundle may produce deeper heading paths."
                    ),
                )
            )
        if chunks and not chunks[0].headings:
            warnings.append(
                ParseWarning(
                    code="no_heading_in_range",
                    message="No heading found in this range.",
                )
            )

        stats = self._compute_eval_stats(chunks, cfg.resolved_max_tokens())
        resp = DocumentChunkResponse(chunks=chunks, stats=stats, warnings=warnings)
        self._cache[cache_key] = resp
        if len(self._cache) > self._max_cache_entries:
            self._cache.popitem(last=False)
        return resp


docling_service = DoclingService()
