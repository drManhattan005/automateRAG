from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any

from app.chunker.metadata import EXTRACTORS, find_document_effective_date
from app.chunker.presets import PRESETS
from app.chunker.tokenizer import count_tokens
from app.models.schemas import (
    Block,
    Chunk,
    ChunkDiagnostics,
    ChunkRequest,
    ChunkResponse,
    ChunkStats,
    ParseResult,
    PresetInfo,
    SourceFormat,
)

# Sentence boundary regex respecting e.g., i.e., decimals, versions, URLs
_ABBREV_PROTECT_RE = re.compile(
    r"\b(?:e\.g|i\.e|etc|vs|Dr|Mr|Mrs|Ms|Prof|Inc|Ltd|Sr|Jr|No|Fig|Sec|Vol)\.",
    re.IGNORECASE,
)
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(\[`])")
_DEFINITION_RE = re.compile(r'^\s*["“][^"”]+["”]\s+(?:means|refers\s+to)\b', re.IGNORECASE)


@dataclass
class Section:
    heading_path: list[str]
    heading_level: int
    blocks: list[Block] = field(default_factory=list)


@dataclass
class DraftChunk:
    text: str
    heading_path: list[str]
    heading_level: int
    blocks: list[Block]
    oversize: bool = False
    split_forced: bool = False
    merged_sections: bool = False
    overlap_tokens_actual: int = 0
    table: list[list[str]] | None = None


def split_sentences(text: str) -> list[str]:
    """Split text into sentences while respecting common abbreviations, decimals, and URLs."""
    if not text.strip():
        return []
    # Temporarily replace dots in abbreviations, URLs, and decimals/versions
    protected = text
    placeholders: list[tuple[str, str]] = []

    def _sub_protect(pattern: re.Pattern[str], s: str) -> str:
        def _repl(m: re.Match[str]) -> str:
            token = f"__PROT{len(placeholders)}__"
            placeholders.append((token, m.group(0)))
            return token

        return pattern.sub(_repl, s)

    protected = _sub_protect(re.compile(r"https?://\S+"), protected)
    protected = _sub_protect(_ABBREV_PROTECT_RE, protected)
    protected = _sub_protect(re.compile(r"\b\d+(?:\.\d+)+\b"), protected)
    protected = _sub_protect(re.compile(r"\bv\d+(?:\.\d+)+\b", re.IGNORECASE), protected)

    raw_parts = _SENTENCE_SPLIT_RE.split(protected)
    sentences: list[str] = []
    for part in raw_parts:
        restored = part
        for token, orig in placeholders:
            restored = restored.replace(token, orig)
        restored = restored.strip()
        if restored:
            sentences.append(restored)
    return sentences if sentences else [text.strip()]


def _format_table_rows(rows: list[list[str]], has_header: bool) -> str:
    if not rows:
        return ""
    if has_header and len(rows) > 1:
        headers = rows[0]
        lines: list[str] = []
        for row in rows[1:]:
            pairs = []
            for idx, val in enumerate(row):
                h = headers[idx] if idx < len(headers) and headers[idx] else f"c{idx + 1}"
                pairs.append(f"{h}: {val}")
            lines.append(" | ".join(pairs))
        return "\n".join(lines)
    col_count = max(len(r) for r in rows)
    col_header = "Columns: " + " | ".join(f"c{i + 1}" for i in range(col_count))
    body = "\n".join(" | ".join(c for c in row) for row in rows)
    return f"{col_header}\n{body}"


def build_sections(blocks: list[Block], doc_title: str | None) -> list[Section]:
    """Walk blocks with a heading_path stack and group into Sections."""
    sections: list[Section] = []
    stack: list[tuple[int, str]] = []
    default_root = doc_title or "Document"
    current: Section | None = None

    for blk in blocks:
        if blk.type == "heading":
            lvl = blk.level or 1
            while stack and stack[-1][0] >= lvl:
                stack.pop()
            stack.append((lvl, blk.text))
            if current is not None and current.blocks:
                sections.append(current)
            current = Section(
                heading_path=[t for _, t in stack],
                heading_level=lvl,
                blocks=[],
            )
        else:
            if current is None:
                current = Section(
                    heading_path=[default_root],
                    heading_level=1,
                    blocks=[],
                )
            current.blocks.append(blk)

    if current is not None and current.blocks:
        sections.append(current)
    return sections


def _render_block_text(blk: Block) -> str:
    if blk.type == "table" and blk.rows:
        return _format_table_rows(blk.rows, blk.has_header)
    if blk.type == "list" and blk.items:
        return "\n".join(f"- {item}" for item in blk.items)
    return blk.text


def _split_long_text_with_overlap(
    text: str,
    heading_path: list[str],
    heading_level: int,
    blocks: list[Block],
    max_tokens: int,
    overlap_enabled: bool,
    overlap_tokens: int,
    diag: ChunkDiagnostics,
) -> list[DraftChunk]:
    """Split a long paragraph/text at sentence boundaries, or clause boundaries if forced."""
    sentences = split_sentences(text)
    chunks: list[DraftChunk] = []
    curr_sents: list[str] = []
    prev_tail_sents: list[str] = []
    first_chunk = True

    def _emit(sents: list[str], overlap_actual: int, forced: bool = False, oversize: bool = False) -> None:
        txt = " ".join(sents).strip()
        if txt:
            chunks.append(
                DraftChunk(
                    text=txt,
                    heading_path=heading_path,
                    heading_level=heading_level,
                    blocks=blocks,
                    oversize=oversize,
                    split_forced=forced,
                    overlap_tokens_actual=overlap_actual,
                )
            )

    for sent in sentences:
        sent_tokens = count_tokens(sent)
        if sent_tokens > max_tokens:
            # Flush current
            if curr_sents:
                ov = count_tokens(" ".join(prev_tail_sents)) if (not first_chunk and prev_tail_sents) else 0
                _emit(curr_sents, ov)
                first_chunk = False
                curr_sents = []
                prev_tail_sents = []

            # Force split at clause boundary (semicolon, comma)
            clauses = [c.strip() for c in re.split(r"(?<=[;,])\s+", sent) if c.strip()]
            if len(clauses) > 1:
                c_buf: list[str] = []
                for cl in clauses:
                    cand = " ".join(c_buf + [cl])
                    if c_buf and count_tokens(cand) > max_tokens:
                        diag.forced_splits += 1
                        _emit(c_buf, 0, forced=True)
                        c_buf = [cl]
                    else:
                        c_buf.append(cl)
                if c_buf:
                    txt = " ".join(c_buf)
                    is_ov = count_tokens(txt) > max_tokens
                    if is_ov:
                        diag.oversize_blocks += 1
                    diag.forced_splits += 1
                    _emit(c_buf, 0, forced=True, oversize=is_ov)
            else:
                diag.oversize_blocks += 1
                diag.forced_splits += 1
                _emit([sent], 0, forced=True, oversize=True)
            continue

        cand_sents = curr_sents + [sent]
        if curr_sents and count_tokens(" ".join(cand_sents)) > max_tokens:
            ov_actual = 0
            if not first_chunk and overlap_enabled and prev_tail_sents:
                ov_actual = count_tokens(" ".join(prev_tail_sents))
            _emit(curr_sents, ov_actual)
            first_chunk = False

            # Compute sentence-level overlap for next chunk
            new_tail: list[str] = []
            if overlap_enabled and overlap_tokens > 0:
                acc: list[str] = []
                for s in reversed(curr_sents):
                    test_acc = [s] + acc
                    if count_tokens(" ".join(test_acc)) <= overlap_tokens:
                        acc = test_acc
                    else:
                        break
                if not acc:
                    diag.overlap_skipped_boundaries += 1
                new_tail = acc
            prev_tail_sents = new_tail
            curr_sents = list(new_tail) + [sent]
            # If overlap + sent itself > max_tokens, drop overlap for this chunk
            if count_tokens(" ".join(curr_sents)) > max_tokens:
                curr_sents = [sent]
                prev_tail_sents = []
        else:
            curr_sents.append(sent)

    if curr_sents:
        ov_actual = 0
        if not first_chunk and overlap_enabled and prev_tail_sents:
            ov_actual = count_tokens(" ".join(prev_tail_sents))
        _emit(curr_sents, ov_actual)

    return chunks


def _split_table_block(
    blk: Block,
    heading_path: list[str],
    heading_level: int,
    max_tokens: int,
    row_group_mode: bool,
    diag: ChunkDiagnostics,
) -> list[DraftChunk]:
    """Split a table block by rows, repeating the header row on every chunk."""
    rows = blk.rows or []
    if not rows:
        return []
    header = rows[0] if blk.has_header else None
    data_rows = rows[1:] if (blk.has_header and len(rows) > 1) else rows
    if not data_rows:
        txt = _format_table_rows(rows, blk.has_header)
        toks = count_tokens(txt)
        if toks > max_tokens:
            diag.oversize_blocks += 1
        return [
            DraftChunk(
                text=txt,
                heading_path=heading_path,
                heading_level=heading_level,
                blocks=[blk],
                oversize=toks > max_tokens,
                table=rows,
            )
        ]

    chunks: list[DraftChunk] = []
    if row_group_mode:
        # Catalogue mode: one row per chunk (or small group if tiny, but 1 product = 1 chunk)
        for row in data_rows:
            chunk_rows = ([header] if header else []) + [row]
            txt = _format_table_rows(chunk_rows, blk.has_header)
            toks = count_tokens(txt)
            if toks > max_tokens:
                diag.oversize_blocks += 1
            sub_blk = blk.model_copy(update={"rows": chunk_rows, "text": txt})
            chunks.append(
                DraftChunk(
                    text=txt,
                    heading_path=heading_path,
                    heading_level=heading_level,
                    blocks=[sub_blk],
                    oversize=toks > max_tokens,
                    table=chunk_rows,
                )
            )
        return chunks

    # Non-catalogue: pack as many rows as fit within max_tokens
    buf_rows: list[list[str]] = []
    for row in data_rows:
        cand_rows = ([header] if header else []) + buf_rows + [row]
        cand_txt = _format_table_rows(cand_rows, blk.has_header)
        if buf_rows and count_tokens(cand_txt) > max_tokens:
            emitted_rows = ([header] if header else []) + buf_rows
            emitted_txt = _format_table_rows(emitted_rows, blk.has_header)
            sub_blk = blk.model_copy(update={"rows": emitted_rows, "text": emitted_txt})
            chunks.append(
                DraftChunk(
                    text=emitted_txt,
                    heading_path=heading_path,
                    heading_level=heading_level,
                    blocks=[sub_blk],
                    table=emitted_rows,
                )
            )
            buf_rows = [row]
        else:
            buf_rows.append(row)

    if buf_rows:
        emitted_rows = ([header] if header else []) + buf_rows
        emitted_txt = _format_table_rows(emitted_rows, blk.has_header)
        toks = count_tokens(emitted_txt)
        if toks > max_tokens:
            diag.oversize_blocks += 1
        sub_blk = blk.model_copy(update={"rows": emitted_rows, "text": emitted_txt})
        chunks.append(
            DraftChunk(
                text=emitted_txt,
                heading_path=heading_path,
                heading_level=heading_level,
                blocks=[sub_blk],
                oversize=toks > max_tokens,
                table=emitted_rows,
            )
        )
    return chunks


def _split_list_block(
    blk: Block,
    intro_text: str | None,
    heading_path: list[str],
    heading_level: int,
    max_tokens: int,
    diag: ChunkDiagnostics,
) -> list[DraftChunk]:
    """Split a long list at item boundaries, repeating the intro line in each chunk."""
    items = blk.items or [blk.text]
    chunks: list[DraftChunk] = []
    buf: list[str] = []

    def _render(itms: list[str]) -> str:
        body = "\n".join(f"- {it}" for it in itms)
        return f"{intro_text}\n{body}" if intro_text else body

    for item in items:
        cand_txt = _render(buf + [item])
        if buf and count_tokens(cand_txt) > max_tokens:
            chunks.append(
                DraftChunk(
                    text=_render(buf),
                    heading_path=heading_path,
                    heading_level=heading_level,
                    blocks=[blk],
                )
            )
            buf = [item]
        else:
            buf.append(item)

    if buf:
        txt = _render(buf)
        toks = count_tokens(txt)
        if toks > max_tokens:
            diag.oversize_blocks += 1
        chunks.append(
            DraftChunk(
                text=txt,
                heading_path=heading_path,
                heading_level=heading_level,
                blocks=[blk],
                oversize=toks > max_tokens,
            )
        )
    return chunks


def _split_code_block(
    blk: Block,
    heading_path: list[str],
    heading_level: int,
    max_tokens: int,
    diag: ChunkDiagnostics,
) -> list[DraftChunk]:
    """Keep code block whole if <= max_tokens; else split only at top-level blank lines."""
    if count_tokens(blk.text) <= max_tokens:
        return [
            DraftChunk(
                text=blk.text,
                heading_path=heading_path,
                heading_level=heading_level,
                blocks=[blk],
            )
        ]

    parts = re.split(r"\n\s*\n(?=\S)", blk.text)
    if len(parts) <= 1:
        diag.oversize_blocks += 1
        return [
            DraftChunk(
                text=blk.text,
                heading_path=heading_path,
                heading_level=heading_level,
                blocks=[blk],
                oversize=True,
            )
        ]

    chunks: list[DraftChunk] = []
    buf: list[str] = []
    for p in parts:
        cand = "\n\n".join(buf + [p])
        if buf and count_tokens(cand) > max_tokens:
            chunks.append(
                DraftChunk(
                    text="\n\n".join(buf),
                    heading_path=heading_path,
                    heading_level=heading_level,
                    blocks=[blk],
                )
            )
            buf = [p]
        else:
            buf.append(p)
    if buf:
        txt = "\n\n".join(buf)
        is_ov = count_tokens(txt) > max_tokens
        if is_ov:
            diag.oversize_blocks += 1
        chunks.append(
            DraftChunk(
                text=txt,
                heading_path=heading_path,
                heading_level=heading_level,
                blocks=[blk],
                oversize=is_ov,
            )
        )
    return chunks


def _chunk_section(
    sec: Section,
    preset: PresetInfo,
    req: ChunkRequest,
    diag: ChunkDiagnostics,
) -> list[DraftChunk]:
    """Chunk a single Section according to preset unit and user size/overlap rules."""
    row_group_mode = preset.unit == "row_group"

    # If catalogue row_group mode and section has tables, split tables row-by-row
    # Otherwise, if whole section fits within max_tokens (and not row_group with table), emit 1 chunk
    has_table = any(b.type == "table" for b in sec.blocks)
    full_rendered = "\n\n".join(_render_block_text(b) for b in sec.blocks)
    if not (row_group_mode and has_table) and count_tokens(full_rendered) <= req.max_tokens:
        tbl_rows = next((b.rows for b in sec.blocks if b.type == "table" and b.rows), None)
        return [
            DraftChunk(
                text=full_rendered,
                heading_path=sec.heading_path,
                heading_level=sec.heading_level,
                blocks=list(sec.blocks),
                table=tbl_rows,
            )
        ]

    # Walk blocks, grouping into chunks up to max_tokens
    drafts: list[DraftChunk] = []
    buf_blocks: list[Block] = []
    buf_texts: list[str] = []

    def _flush_buf() -> None:
        nonlocal buf_blocks, buf_texts
        if buf_texts:
            drafts.append(
                DraftChunk(
                    text="\n\n".join(buf_texts),
                    heading_path=sec.heading_path,
                    heading_level=sec.heading_level,
                    blocks=list(buf_blocks),
                )
            )
            buf_blocks = []
            buf_texts = []

    i = 0
    blks = sec.blocks
    while i < len(blks):
        blk = blks[i]

        # Keep introducing paragraph (ending with ':' or immediately preceding) with list when it fits
        if (
            blk.type == "paragraph"
            and i + 1 < len(blks)
            and blks[i + 1].type == "list"
            and (blk.text.rstrip().endswith(":") or count_tokens(blk.text) <= 40)
        ):
            list_blk = blks[i + 1]
            combined = f"{blk.text}\n{_render_block_text(list_blk)}"
            if count_tokens(combined) <= req.max_tokens:
                cand_txt = "\n\n".join(buf_texts + [combined])
                if buf_texts and count_tokens(cand_txt) > req.max_tokens:
                    _flush_buf()
                buf_blocks.extend([blk, list_blk])
                buf_texts.append(combined)
                i += 2
                continue
            else:
                _flush_buf()
                drafts.extend(
                    _split_list_block(
                        list_blk,
                        blk.text,
                        sec.heading_path,
                        sec.heading_level,
                        req.max_tokens,
                        diag,
                    )
                )
                i += 2
                continue

        if blk.type == "table":
            _flush_buf()
            drafts.extend(
                _split_table_block(
                    blk,
                    sec.heading_path,
                    sec.heading_level,
                    req.max_tokens,
                    row_group_mode,
                    diag,
                )
            )
            i += 1
            continue

        if blk.type == "list":
            _flush_buf()
            drafts.extend(
                _split_list_block(
                    blk,
                    None,
                    sec.heading_path,
                    sec.heading_level,
                    req.max_tokens,
                    diag,
                )
            )
            i += 1
            continue

        if blk.type == "code":
            rendered = _render_block_text(blk)
            if count_tokens(rendered) <= req.max_tokens:
                cand = "\n\n".join(buf_texts + [rendered])
                if buf_texts and count_tokens(cand) > req.max_tokens:
                    _flush_buf()
                buf_blocks.append(blk)
                buf_texts.append(rendered)
            else:
                _flush_buf()
                drafts.extend(
                    _split_code_block(
                        blk, sec.heading_path, sec.heading_level, req.max_tokens, diag
                    )
                )
            i += 1
            continue

        # Paragraph or quote
        rendered = _render_block_text(blk)
        blk_tokens = count_tokens(rendered)
        if blk_tokens > req.max_tokens:
            _flush_buf()
            # Policy definition stays whole if possible, otherwise split
            if preset.name == "policy" and _DEFINITION_RE.match(rendered):
                diag.oversize_blocks += 1
                drafts.append(
                    DraftChunk(
                        text=rendered,
                        heading_path=sec.heading_path,
                        heading_level=sec.heading_level,
                        blocks=[blk],
                        oversize=True,
                    )
                )
            else:
                drafts.extend(
                    _split_long_text_with_overlap(
                        rendered,
                        sec.heading_path,
                        sec.heading_level,
                        [blk],
                        req.max_tokens,
                        req.overlap_enabled,
                        req.overlap_tokens or 0,
                        diag,
                    )
                )
            i += 1
            continue

        cand = "\n\n".join(buf_texts + [rendered])
        if buf_texts and count_tokens(cand) > req.max_tokens:
            _flush_buf()
        buf_blocks.append(blk)
        buf_texts.append(rendered)
        i += 1

    _flush_buf()
    return drafts


def _merge_small_chunks(
    drafts: list[DraftChunk],
    min_tokens: int,
    max_tokens: int,
    diag: ChunkDiagnostics,
) -> list[DraftChunk]:
    """Merge chunks below min_tokens into an adjacent chunk in the same section."""
    if len(drafts) <= 1:
        return drafts
    limit = int(math.floor(max_tokens * 1.15))
    result = list(drafts)
    changed = True
    while changed and len(result) > 1:
        changed = False
        for idx, ch in enumerate(result):
            if ch.table is not None:
                continue
            if count_tokens(ch.text) < min_tokens:
                # Try previous in same section
                if (
                    idx > 0
                    and result[idx - 1].heading_path == ch.heading_path
                    and result[idx - 1].table is None
                ):
                    combined = f"{result[idx - 1].text}\n\n{ch.text}"
                    if count_tokens(combined) <= limit:
                        result[idx - 1] = DraftChunk(
                            text=combined,
                            heading_path=ch.heading_path,
                            heading_level=ch.heading_level,
                            blocks=result[idx - 1].blocks + ch.blocks,
                            oversize=result[idx - 1].oversize or ch.oversize,
                            split_forced=result[idx - 1].split_forced or ch.split_forced,
                            merged_sections=result[idx - 1].merged_sections or ch.merged_sections,
                            overlap_tokens_actual=result[idx - 1].overlap_tokens_actual,
                        )
                        result.pop(idx)
                        diag.merged_small_chunks += 1
                        changed = True
                        break
                # Try next in same section
                if (
                    idx + 1 < len(result)
                    and result[idx + 1].heading_path == ch.heading_path
                    and result[idx + 1].table is None
                ):
                    combined = f"{ch.text}\n\n{result[idx + 1].text}"
                    if count_tokens(combined) <= limit:
                        result[idx + 1] = DraftChunk(
                            text=combined,
                            heading_path=ch.heading_path,
                            heading_level=ch.heading_level,
                            blocks=ch.blocks + result[idx + 1].blocks,
                            oversize=ch.oversize or result[idx + 1].oversize,
                            split_forced=ch.split_forced or result[idx + 1].split_forced,
                            merged_sections=ch.merged_sections or result[idx + 1].merged_sections,
                            overlap_tokens_actual=ch.overlap_tokens_actual,
                        )
                        result.pop(idx)
                        diag.merged_small_chunks += 1
                        changed = True
                        break
    return result


def _merge_short_sibling_sections(
    drafts: list[DraftChunk],
    min_tokens: int,
    max_tokens: int,
) -> list[DraftChunk]:
    """Combine consecutive sibling sections that are each below min_tokens under parent path."""
    if len(drafts) <= 1:
        return drafts
    out: list[DraftChunk] = []
    i = 0
    while i < len(drafts):
        curr = drafts[i]
        if (
            i + 1 < len(drafts)
            and len(curr.heading_path) >= 2
            and len(drafts[i + 1].heading_path) == len(curr.heading_path)
            and curr.heading_path[:-1] == drafts[i + 1].heading_path[:-1]
            and curr.table is None
            and drafts[i + 1].table is None
            and count_tokens(curr.text) < min_tokens
            and count_tokens(drafts[i + 1].text) < min_tokens
        ):
            nxt = drafts[i + 1]
            combined = f"{curr.heading_path[-1]}\n{curr.text}\n\n{nxt.heading_path[-1]}\n{nxt.text}"
            if count_tokens(combined) <= max_tokens:
                parent_path = curr.heading_path[:-1]
                out.append(
                    DraftChunk(
                        text=combined,
                        heading_path=parent_path,
                        heading_level=max(1, len(parent_path)),
                        blocks=curr.blocks + nxt.blocks,
                        merged_sections=True,
                    )
                )
                i += 2
                continue
        out.append(curr)
        i += 1
    return out


def chunk_document(
    parse_result: ParseResult,
    req: ChunkRequest,
    doc_id: str,
    source_filename: str,
    source_format: SourceFormat,
) -> ChunkResponse:
    """Run the unified chunking engine on a parsed document."""
    preset = PRESETS[req.doc_type]
    diag = ChunkDiagnostics()
    doc_info = dict(parse_result.doc_info)
    doc_title = doc_info.get("title")

    # Resolve document-level effective_date if policy or needed
    first_page_text = "\n".join(
        b.text for b in parse_result.blocks if b.page in (None, 1)
    )
    eff_date = find_document_effective_date(doc_info, first_page_text)
    if eff_date:
        doc_info["_resolved_effective_date"] = eff_date

    sections = build_sections(parse_result.blocks, doc_title)
    drafts: list[DraftChunk] = []
    for sec in sections:
        drafts.extend(_chunk_section(sec, preset, req, diag))

    drafts = _merge_small_chunks(drafts, preset.min_tokens, req.max_tokens, diag)
    drafts = _merge_short_sibling_sections(drafts, preset.min_tokens, req.max_tokens)

    # Deduplicate exact-duplicate chunks (same normalized text and heading_path)
    seen: set[tuple[str, tuple[str, ...]]] = set()
    deduped: list[DraftChunk] = []
    for d in drafts:
        key = (re.sub(r"\s+", " ", d.text.strip()), tuple(d.heading_path))
        if key in seen:
            diag.dropped_duplicates += 1
            continue
        seen.add(key)
        deduped.append(d)

    all_warning_codes = [w.code for w in parse_result.warnings]
    total_chunks = len(deduped)
    final_chunks: list[Chunk] = []

    for idx, d in enumerate(deduped):
        chunk_id = f"{doc_id}-{idx:04d}"
        prev_id = f"{doc_id}-{idx - 1:04d}" if idx > 0 else None
        next_id = f"{doc_id}-{idx + 1:04d}" if idx + 1 < total_chunks else None

        heading_prefix = " > ".join(d.heading_path)
        diag.heading_path_tokens_max = max(
            diag.heading_path_tokens_max, count_tokens(heading_prefix)
        )
        text_for_embedding = f"{heading_prefix}\n{d.text}" if heading_prefix else d.text
        tok_count = count_tokens(d.text)
        pages = [b.page for b in d.blocks if b.page is not None]
        page_start = min(pages) if pages else None
        page_end = max(pages) if pages else None
        block_types = sorted({b.type for b in d.blocks})

        # Run preset extractors
        extra: dict[str, Any] = {}
        for ext_name in preset.extractors:
            fn = EXTRACTORS.get(ext_name)
            if fn is not None:
                res = fn(d.text, d.heading_path, d.blocks, doc_info)
                if res:
                    extra.update(res)

        final_chunks.append(
            Chunk(
                text=d.text,
                text_for_embedding=text_for_embedding,
                token_count=tok_count,
                oversize=d.oversize,
                split_forced=d.split_forced,
                merged_sections=d.merged_sections,
                table=d.table,
                doc_id=doc_id,
                chunk_id=chunk_id,
                doc_type=req.doc_type,
                source_filename=source_filename,
                source_format=source_format,
                heading_path=d.heading_path,
                heading_level=d.heading_level,
                page_start=page_start,
                page_end=page_end,
                block_types=block_types,
                char_count=len(d.text),
                overlap_tokens_actual=d.overlap_tokens_actual,
                chunk_index=idx,
                prev_chunk_id=prev_id,
                next_chunk_id=next_id,
                doc_title=doc_title,
                parse_warnings=all_warning_codes,
                max_tokens=req.max_tokens,
                overlap_enabled=req.overlap_enabled,
                overlap_tokens=req.overlap_tokens or 0,
                extra=extra,
            )
        )

    token_counts = sorted(c.token_count for c in final_chunks)
    if token_counts:
        p95_idx = min(len(token_counts) - 1, int(math.ceil(0.95 * len(token_counts))) - 1)
        stats = ChunkStats(
            chunk_count=len(final_chunks),
            avg_tokens=round(sum(token_counts) / len(token_counts), 1),
            min_tokens=token_counts[0],
            max_tokens=token_counts[-1],
            p95_tokens=token_counts[p95_idx],
            oversize_count=sum(1 for c in final_chunks if c.oversize),
            split_forced_count=sum(1 for c in final_chunks if c.split_forced),
            chunks_with_overlap=sum(1 for c in final_chunks if c.overlap_tokens_actual > 0),
            extractor_coverage={
                ext: round(
                    sum(1 for c in final_chunks if ext in c.extra) / len(final_chunks) * 100.0, 1
                )
                for ext in preset.extractors
            },
        )
    else:
        stats = ChunkStats(
            chunk_count=0,
            avg_tokens=0.0,
            min_tokens=0,
            max_tokens=0,
            p95_tokens=0,
            oversize_count=0,
            split_forced_count=0,
            chunks_with_overlap=0,
            extractor_coverage={ext: 0.0 for ext in preset.extractors},
        )

    return ChunkResponse(
        stats=stats,
        chunks=final_chunks,
        diagnostics=diag,
        settings_used=req,
    )
