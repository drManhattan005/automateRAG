from __future__ import annotations

import shutil
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

from app.models.schemas import ChunkResponse, ParseResult, SourceFormat


@dataclass
class SessionData:
    session_id: str
    doc_id: str
    filename: str
    source_format: SourceFormat
    pages: int | None
    parse_result: ParseResult
    dir_path: Path
    created_at: float = field(default_factory=time.time)
    chunk_response: ChunkResponse | None = None


class SessionStore:
    """In-memory index backed by per-session temp directories. No database."""

    def __init__(self, base_dir: str | None = None) -> None:
        if base_dir:
            self.base_dir = Path(base_dir)
            self.base_dir.mkdir(parents=True, exist_ok=True)
        else:
            self.base_dir = Path(tempfile.mkdtemp(prefix="doc2rag_sessions_"))
        self._sessions: dict[str, SessionData] = {}

    def create_session_dir(self, session_id: str) -> Path:
        sdir = self.base_dir / session_id
        sdir.mkdir(parents=True, exist_ok=True)
        return sdir

    def put(self, data: SessionData) -> None:
        self._sessions[data.session_id] = data

    def get(self, session_id: str) -> SessionData | None:
        return self._sessions.get(session_id)

    def cleanup_expired(self, ttl_seconds: int) -> int:
        now = time.time()
        expired_ids = [
            sid
            for sid, data in self._sessions.items()
            if (now - data.created_at) > ttl_seconds
        ]
        for sid in expired_ids:
            data = self._sessions.pop(sid, None)
            if data and data.dir_path.exists():
                shutil.rmtree(data.dir_path, ignore_errors=True)
        return len(expired_ids)


session_store = SessionStore()
