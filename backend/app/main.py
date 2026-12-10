from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.docling_routes import docling_router
from app.api.routes import router
from app.api.store import session_store
from app.chunker.docling_service import docling_service
from app.config.app_config import load_app_config
from app.config.settings import get_settings
from app.parsers.base import ParseError


async def _cleanup_loop() -> None:
    while True:
        await asyncio.sleep(60)
        ttl = get_settings().SESSION_TTL_SECONDS
        session_store.cleanup_expired(ttl)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    cleanup_task = asyncio.create_task(_cleanup_loop())
    warmup_task = asyncio.create_task(asyncio.to_thread(docling_service.warmup, load_app_config()))
    try:
        yield
    finally:
        cleanup_task.cancel()
        warmup_task.cancel()
        for t in (cleanup_task, warmup_task):
            try:
                await t
            except asyncio.CancelledError:
                pass


app = FastAPI(
    title="Doc-to-RAG Studio",
    version="0.1.0",
    description="Milestone 1: Upload, configure, parse, chunk, and inspect structured documents.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(ParseError)
async def parse_error_handler(_request: Request, exc: ParseError) -> JSONResponse:
    return JSONResponse(
        status_code=400,
        content={"code": exc.code, "detail": exc.detail},
    )


@app.exception_handler(HTTPException)
async def http_exception_handler(_request: Request, exc: HTTPException) -> JSONResponse:
    if isinstance(exc.detail, dict) and "code" in exc.detail and "detail" in exc.detail:
        return JSONResponse(status_code=exc.status_code, content=exc.detail)
    return JSONResponse(
        status_code=exc.status_code,
        content={"code": f"http_{exc.status_code}", "detail": str(exc.detail)},
    )


app.include_router(router)
app.include_router(docling_router)
