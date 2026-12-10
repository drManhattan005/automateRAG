from __future__ import annotations

import html
import re
from pathlib import Path
from typing import Any

import yaml
from markdown_it import MarkdownIt
from markdown_it.token import Token

from app.models.schemas import Block, ParseResult, ParseWarning, SourceInfo
from app.parsers.base import ParseError, cleanup_text, postprocess_blocks, render_table_text

_FRONTMATTER_RE = re.compile(r"\A---\s*\n(.*?)\n---\s*(?:\n|\Z)", re.DOTALL)
_HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
_SUMMARY_RE = re.compile(r"<summary[^>]*>(.*?)</summary>", re.IGNORECASE | re.DOTALL)
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_BADGE_LINE_RE = re.compile(
    r"^\s*(?:\[!\[[^\]]*\]\([^\)]*\)\]\([^\)]*\)|!\[[^\]]*\]\([^\)]*\))\s*$"
)


def extract_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    """Extract YAML front matter if present at the top of a Markdown file."""
    match = _FRONTMATTER_RE.match(text)
    if not match:
        return {}, text
    raw_yaml = match.group(1)
    body = text[match.end() :]
    try:
        parsed = yaml.safe_load(raw_yaml)
        if isinstance(parsed, dict):
            doc_info = {}
            for key in ("title", "version", "date", "effective_date"):
                if key in parsed and parsed[key] is not None:
                    doc_info[key] = str(parsed[key])
            return doc_info, body
    except yaml.YAMLError:
        pass
    return {}, body


def strip_badge_only_lines(text: str) -> str:
    """Drop lines consisting solely of Markdown badge or image links."""
    kept: list[str] = []
    in_fence = False
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("```") or stripped.startswith("~~~"):
            in_fence = not in_fence
            kept.append(line)
            continue
        if not in_fence and _BADGE_LINE_RE.match(line):
            continue
        kept.append(line)
    return "\n".join(kept)


def render_inline_tokens(children: list[Token] | None) -> str:
    """Extract clean text from markdown-it inline tokens, keeping inline code ticks."""
    if not children:
        return ""
    parts: list[str] = []
    for tok in children:
        if tok.type == "text":
            parts.append(tok.content)
        elif tok.type == "code_inline":
            parts.append(f"`{tok.content}`")
        elif tok.type in ("softbreak", "hardbreak"):
            parts.append(" ")
        elif tok.type == "image":
            alt = tok.content or tok.attrGet("alt") or ""
            if not alt and tok.children:
                alt = render_inline_tokens(tok.children)
            if alt:
                parts.append(alt)
        elif tok.type == "html_inline":
            stripped = _HTML_TAG_RE.sub("", _HTML_COMMENT_RE.sub("", tok.content))
            if stripped:
                parts.append(html.unescape(stripped))
        # link_open/close, strong_open/close, em_open/close, s_open/close:
        # inner text tokens are emitted directly as siblings in children
    return cleanup_text("".join(parts))


def parse_html_block(raw_html: str, current_heading_level: int) -> list[Block]:
    """Convert an HTML block to heading/paragraph blocks, ignoring comments."""
    without_comments = _HTML_COMMENT_RE.sub("", raw_html).strip()
    if not without_comments:
        return []

    blocks: list[Block] = []
    summary_match = _SUMMARY_RE.search(without_comments)
    if summary_match:
        summary_text = cleanup_text(html.unescape(_HTML_TAG_RE.sub("", summary_match.group(1))))
        if summary_text:
            level = min(4, max(1, current_heading_level + 1))
            blocks.append(
                Block(
                    type="heading",
                    text=summary_text,
                    level=level,
                    source=SourceInfo(format="markdown"),
                    confidence=0.85,
                )
            )
        without_comments = _SUMMARY_RE.sub("", without_comments)

    plain = cleanup_text(html.unescape(_HTML_TAG_RE.sub(" ", without_comments)))
    if plain:
        blocks.append(
            Block(
                type="paragraph",
                text=plain,
                source=SourceInfo(format="markdown"),
                confidence=0.9,
            )
        )
    return blocks


def parse_markdown(path: Path) -> ParseResult:
    """Parse a Markdown file into unified Blocks, Outline, and Diagnostics."""
    try:
        raw_bytes = path.read_bytes()
    except OSError as exc:
        raise ParseError("corrupt_file", f"Could not read Markdown file: {exc}") from exc

    try:
        raw_text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError:
        try:
            raw_text = raw_bytes.decode("latin-1")
        except UnicodeDecodeError as exc:
            raise ParseError("corrupt_file", "Markdown file is not valid text.") from exc

    doc_info, body_text = extract_frontmatter(raw_text)
    body_text = strip_badge_only_lines(body_text)

    md = MarkdownIt("commonmark").enable("table")
    tokens = md.parse(body_text)

    blocks: list[Block] = []
    warnings: list[ParseWarning] = []
    current_heading_level = 0
    i = 0
    n = len(tokens)

    while i < n:
        tok = tokens[i]

        if tok.type == "heading_open":
            level = min(4, max(1, int(tok.tag[1:]) if tok.tag[1:].isdigit() else 1))
            current_heading_level = level
            text = ""
            if i + 1 < n and tokens[i + 1].type == "inline":
                text = render_inline_tokens(tokens[i + 1].children)
            if text:
                blocks.append(
                    Block(
                        type="heading",
                        text=text,
                        level=level,
                        source=SourceInfo(format="markdown"),
                        confidence=1.0,
                    )
                )
            i += 3  # heading_open, inline, heading_close
            continue

        if tok.type in ("fence", "code_block"):
            lang = (tok.info or "").strip().split()[0] if tok.info else None
            code_text = tok.content.rstrip("\n")
            if code_text.strip():
                blocks.append(
                    Block(
                        type="code",
                        text=code_text,
                        lang=lang or None,
                        source=SourceInfo(format="markdown"),
                        confidence=1.0,
                    )
                )
            i += 1
            continue

        if tok.type == "table_open":
            rows: list[list[str]] = []
            current_row: list[str] = []
            i += 1
            while i < n and tokens[i].type != "table_close":
                t = tokens[i]
                if t.type == "tr_open":
                    current_row = []
                elif t.type == "tr_close":
                    if current_row:
                        rows.append(current_row)
                elif t.type in ("th_open", "td_open"):
                    cell_text = ""
                    if i + 1 < n and tokens[i + 1].type == "inline":
                        cell_text = render_inline_tokens(tokens[i + 1].children)
                    current_row.append(cell_text)
                i += 1
            if rows:
                blocks.append(
                    Block(
                        type="table",
                        text=render_table_text(rows, has_header=True),
                        rows=rows,
                        has_header=True,
                        source=SourceInfo(format="markdown"),
                        confidence=1.0,
                    )
                )
            i += 1
            continue

        if tok.type in ("bullet_list_open", "ordered_list_open"):
            ordered = tok.type == "ordered_list_open"
            items: list[str] = []
            depth = 1
            max_depth = 1
            i += 1
            while i < n and depth > 0:
                t = tokens[i]
                if t.type in ("bullet_list_open", "ordered_list_open"):
                    depth += 1
                    max_depth = max(max_depth, depth)
                elif t.type in ("bullet_list_close", "ordered_list_close"):
                    depth -= 1
                elif t.type == "inline":
                    item_txt = render_inline_tokens(t.children)
                    if item_txt:
                        prefix = "  " * (depth - 1)
                        items.append(f"{prefix}{item_txt}")
                i += 1
            if items:
                blocks.append(
                    Block(
                        type="list",
                        text="\n".join(items),
                        level=min(4, max_depth),
                        ordered=ordered,
                        items=items,
                        source=SourceInfo(format="markdown"),
                        confidence=1.0,
                    )
                )
            continue

        if tok.type == "blockquote_open":
            quote_parts: list[str] = []
            depth = 1
            i += 1
            while i < n and depth > 0:
                t = tokens[i]
                if t.type == "blockquote_open":
                    depth += 1
                elif t.type == "blockquote_close":
                    depth -= 1
                elif t.type == "inline":
                    txt = render_inline_tokens(t.children)
                    if txt:
                        quote_parts.append(txt)
                i += 1
            if quote_parts:
                blocks.append(
                    Block(
                        type="quote",
                        text="\n".join(quote_parts),
                        source=SourceInfo(format="markdown"),
                        confidence=1.0,
                    )
                )
            continue

        if tok.type == "html_block":
            html_blocks = parse_html_block(tok.content, current_heading_level)
            blocks.extend(html_blocks)
            i += 1
            continue

        if tok.type == "paragraph_open":
            text = ""
            if i + 1 < n and tokens[i + 1].type == "inline":
                text = render_inline_tokens(tokens[i + 1].children)
            if text:
                blocks.append(
                    Block(
                        type="paragraph",
                        text=text,
                        source=SourceInfo(format="markdown"),
                        confidence=1.0,
                    )
                )
            i += 3
            continue

        i += 1

    out_blocks, outline, warnings = postprocess_blocks(blocks, warnings)
    if not out_blocks:
        raise ParseError(
            "empty_document",
            "The uploaded Markdown file contains no extractable content.",
        )

    if "title" not in doc_info:
        for item in outline:
            if item.level == 1:
                doc_info["title"] = item.text
                break

    return ParseResult(
        blocks=out_blocks,
        outline=outline,
        warnings=warnings,
        diagnostics={"block_count": len(out_blocks), "heading_count": len(outline)},
        doc_info=doc_info,
    )
