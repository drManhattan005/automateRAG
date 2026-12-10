from __future__ import annotations

import re
import unicodedata

from app.models.schemas import Block, OutlineItem, ParseWarning

LIGATURES = {
    "\ufb00": "ff",
    "\ufb01": "fi",
    "\ufb02": "fl",
    "\ufb03": "ffi",
    "\ufb04": "ffl",
    "\ufb05": "st",
    "\ufb06": "st",
}

ZERO_WIDTH_RE = re.compile(r"[\u200b\u200c\u200d\ufeff\u00ad]")
MULTI_SPACE_RE = re.compile(r"[ \t]+")

# Numbering patterns for heading level override
_DECIMAL_HEADING_RE = re.compile(r"^\s*(\d+(?:\.\d+){0,3})\.?\s+\S")
_KEYWORD_HEADING_RE = re.compile(
    r"^\s*(?:Section|Article|Chapter|Appendix)\s+([A-Z]|\d+(?:\.\d+){0,3}|[IVXLCDM]+)\b",
    re.IGNORECASE,
)


class ParseError(Exception):
    """Structured rejection raised by parsers or upload validation."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail


def cleanup_text(text: str, preserve_newlines: bool = False) -> str:
    """Normalize unicode, replace ligatures, strip zero-width chars, and collapse spaces."""
    if not text:
        return ""
    for lig, rep in LIGATURES.items():
        text = text.replace(lig, rep)
    text = unicodedata.normalize("NFKC", text)
    text = ZERO_WIDTH_RE.sub("", text)
    text = text.replace("\u00a0", " ").replace("\u202f", " ")
    if preserve_newlines:
        lines = [MULTI_SPACE_RE.sub(" ", line).rstrip() for line in text.splitlines()]
        return "\n".join(lines).strip()
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def detect_numbering_level(text: str) -> int | None:
    """Infer heading level (1..4) from leading numbering like '4', '4.2', 'Section 4'."""
    stripped = text.strip()
    if not stripped:
        return None

    kw_match = _KEYWORD_HEADING_RE.match(stripped)
    if kw_match:
        token = kw_match.group(1)
        if "." in token:
            return min(4, len(token.split(".")))
        return 1

    dec_match = _DECIMAL_HEADING_RE.match(stripped)
    if dec_match:
        num_str = dec_match.group(1)
        parts = num_str.split(".")
        try:
            first_num = int(parts[0])
        except ValueError:
            return None
        # Guard against years like "2025 Annual Report"
        if len(parts) == 1 and first_num > 50:
            return None
        return min(4, len(parts))

    return None


def render_table_text(rows: list[list[str]], has_header: bool) -> str:
    """Render table rows into a clean plain-text representation."""
    if not rows:
        return ""
    if has_header and len(rows) > 1:
        headers = rows[0]
        lines: list[str] = []
        for row in rows[1:]:
            pairs = []
            for idx, val in enumerate(row):
                h = headers[idx] if idx < len(headers) and headers[idx] else f"col_{idx + 1}"
                pairs.append(f"{h}: {val}")
            lines.append(" | ".join(pairs))
        return "\n".join(lines)
    return "\n".join(" | ".join(cell for cell in row) for row in rows)


def _ends_mid_sentence(text: str) -> bool:
    stripped = text.rstrip()
    if not stripped:
        return False
    return stripped[-1] not in ".!?:;\"')]"


def _starts_lowercase(text: str) -> bool:
    stripped = text.lstrip()
    if not stripped:
        return False
    return stripped[0].islower()


def postprocess_blocks(
    blocks: list[Block],
    warnings: list[ParseWarning],
) -> tuple[list[Block], list[OutlineItem], list[ParseWarning]]:
    """Shared post-processing: normalize, drop empties, merge split sentences, check headings."""
    cleaned: list[Block] = []
    for block in blocks:
        preserve_nl = block.type in ("code", "table", "list")
        norm_text = cleanup_text(block.text, preserve_newlines=preserve_nl)
        if block.type == "table" and block.rows is not None:
            norm_rows = [[cleanup_text(c) for c in row] for row in block.rows]
            norm_rows = [r for r in norm_rows if any(cell for cell in r)]
            if not norm_rows:
                continue
            block = block.model_copy(
                update={
                    "rows": norm_rows,
                    "text": render_table_text(norm_rows, block.has_header),
                }
            )
        elif block.type == "list" and block.items is not None:
            norm_items = [cleanup_text(item) for item in block.items]
            norm_items = [item for item in norm_items if item]
            if not norm_items:
                continue
            block = block.model_copy(
                update={
                    "items": norm_items,
                    "text": "\n".join(norm_items),
                }
            )
        else:
            if not norm_text:
                continue
            block = block.model_copy(update={"text": norm_text})

        cleaned.append(block)

    # Merge adjacent paragraphs only if split mid-sentence
    merged: list[Block] = []
    for block in cleaned:
        if (
            merged
            and merged[-1].type == "paragraph"
            and block.type == "paragraph"
            and _ends_mid_sentence(merged[-1].text)
            and _starts_lowercase(block.text)
        ):
            prev = merged[-1]
            merged[-1] = prev.model_copy(update={"text": f"{prev.text} {block.text}"})
        else:
            merged.append(block)

    # Heading sanity checks: no level skips downward > 1
    out_blocks: list[Block] = []
    outline: list[OutlineItem] = []
    last_heading_level = 0
    skipped_warned = any(w.code == "heading_level_skipped" for w in warnings)

    for block in merged:
        if block.type == "heading":
            level = block.level or 1
            level = max(1, min(4, level))
            if last_heading_level > 0 and level > last_heading_level + 1:
                level = last_heading_level + 1
                if not skipped_warned:
                    warnings.append(
                        ParseWarning(
                            code="heading_level_skipped",
                            message="Demoted a heading whose level skipped more than one step.",
                            page=block.page,
                        )
                    )
                    skipped_warned = True
            last_heading_level = level
            block = block.model_copy(update={"level": level})
            outline.append(
                OutlineItem(
                    level=level,
                    text=block.text,
                    page=block.page,
                    confidence=block.confidence,
                )
            )
        out_blocks.append(block)

    return out_blocks, outline, warnings
