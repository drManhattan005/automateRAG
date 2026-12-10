from __future__ import annotations

from functools import lru_cache

import tiktoken

from app.config.settings import get_settings


@lru_cache(maxsize=2)
def _get_encoding() -> tiktoken.Encoding:
    return tiktoken.get_encoding("cl100k_base")


def count_tokens(text: str, counter_mode: str | None = None) -> int:
    """Count tokens using tiktoken (cl100k_base) by default, or word-based fallback."""
    if not text:
        return 0
    mode = (counter_mode or get_settings().TOKEN_COUNTER).strip().lower()
    if mode == "words":
        words = len(text.split())
        return max(1, int(round(words * 1.3))) if words > 0 else 0
    try:
        enc = _get_encoding()
        return len(enc.encode(text, disallowed_special=()))
    except Exception:
        words = len(text.split())
        return max(1, int(round(words * 1.3))) if words > 0 else 0
