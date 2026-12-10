from __future__ import annotations

import re
import zipfile
from collections import Counter
from pathlib import Path
from typing import Any

from docx import Document
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph
from lxml import etree

from app.models.schemas import Block, ParseResult, ParseWarning, SourceInfo
from app.parsers.base import (
    ParseError,
    cleanup_text,
    detect_numbering_level,
    postprocess_blocks,
    render_table_text,
)

MONOSPACE_KEYWORDS = ("mono", "courier", "consolas", "menlo", "code", "fira", "jetbrains")
_HEADING_STYLE_RE = re.compile(r"^Heading\s+(\d+)$", re.IGNORECASE)
_ORDINAL_PREFIX_RE = re.compile(r"^\s*(?:\d+[\.\)]|[a-zA-Z][\.\)]|\([a-zA-Z0-9]+\))\s+")


def is_monospace_font(font_name: str | None) -> bool:
    if not font_name:
        return False
    low = font_name.lower()
    return any(kw in low for kw in MONOSPACE_KEYWORDS)


def extract_paragraph_text_and_metrics(
    p_elm: Any,
) -> tuple[str, list[tuple[str, float | None, bool, bool]], list[str], int]:
    """
    Extract text from a w:p element, including w:ins and w:hyperlink,
    while ignoring w:del and counting embedded images (w:drawing / w:pict).
    Returns (full_text, runs_info[(text, size_pt, bold, is_mono)], footnote_ids, image_count).
    """
    runs_info: list[tuple[str, float | None, bool, bool]] = []
    footnote_ids: list[str] = []
    image_count = 0

    def _walk(node: Any, in_del: bool = False) -> None:
        nonlocal image_count
        tag = node.tag
        if tag == qn("w:del"):
            return
        if tag in (qn("w:drawing"), qn("w:pict")):
            image_count += 1
            return
        if tag == qn("w:footnoteReference"):
            fid = node.get(qn("w:id"))
            if fid is not None:
                footnote_ids.append(fid)
            return
        if tag == qn("w:r") and not in_del:
            # Check for drawings/footnotes inside run
            for child in node:
                if child.tag in (qn("w:drawing"), qn("w:pict")):
                    image_count += 1
                elif child.tag == qn("w:footnoteReference"):
                    fid = child.get(qn("w:id"))
                    if fid is not None:
                        footnote_ids.append(fid)

            rPr = node.find(qn("w:rPr"))
            bold = False
            size_pt: float | None = None
            is_mono = False
            if rPr is not None:
                b_el = rPr.find(qn("w:b"))
                if b_el is not None and b_el.get(qn("w:val"), "true").lower() not in ("0", "false"):
                    bold = True
                sz_el = rPr.find(qn("w:sz"))
                if sz_el is not None:
                    val = sz_el.get(qn("w:val"))
                    if val and val.isdigit():
                        size_pt = int(val) / 2.0
                rFonts = rPr.find(qn("w:rFonts"))
                if rFonts is not None:
                    fname = (
                        rFonts.get(qn("w:ascii"))
                        or rFonts.get(qn("w:hAnsi"))
                        or rFonts.get(qn("w:cs"))
                    )
                    is_mono = is_monospace_font(fname)

            text_parts: list[str] = []
            for child in node:
                if child.tag == qn("w:t") and child.text:
                    text_parts.append(child.text)
                elif child.tag == qn("w:tab"):
                    text_parts.append("\t")
                elif child.tag == qn("w:br"):
                    text_parts.append("\n")
            run_text = "".join(text_parts)
            if run_text:
                runs_info.append((run_text, size_pt, bold, is_mono))
            return

        for child in node:
            _walk(child, in_del=in_del)

    _walk(p_elm)
    full_text = "".join(r[0] for r in runs_info)
    return full_text, runs_info, footnote_ids, image_count


def load_footnotes(path: Path) -> dict[str, str]:
    """Load footnotes from word/footnotes.xml if present in the DOCX archive."""
    footnotes: dict[str, str] = {}
    try:
        with zipfile.ZipFile(path, "r") as zf:
            if "word/footnotes.xml" not in zf.namelist():
                return footnotes
            xml_bytes = zf.read("word/footnotes.xml")
            root = etree.fromstring(xml_bytes)
            for fn in root.findall(qn("w:footnote")):
                fid = fn.get(qn("w:id"))
                fn_type = fn.get(qn("w:type"))
                if fid is None or fn_type in ("separator", "continuationSeparator"):
                    continue
                texts = [t.text for t in fn.findall(f".//{qn('w:t')}") if t.text]
                joined = cleanup_text("".join(texts))
                if joined:
                    footnotes[fid] = joined
    except Exception:
        return {}
    return footnotes


def load_numbering_formats(doc: Document) -> dict[str, str]:
    """Map numId -> numFmt ('decimal', 'bullet', etc.) from numbering.xml when available."""
    num_map: dict[str, str] = {}
    try:
        part = doc.part.numbering_part
        if part is None:
            return num_map
        root = part.element
        abstract_fmts: dict[str, str] = {}
        for abs_num in root.findall(qn("w:abstractNum")):
            abs_id = abs_num.get(qn("w:abstractNumId"))
            lvl0 = abs_num.find(qn("w:lvl"))
            if abs_id is not None and lvl0 is not None:
                num_fmt = lvl0.find(qn("w:numFmt"))
                if num_fmt is not None:
                    abstract_fmts[abs_id] = num_fmt.get(qn("w:val"), "bullet")
        for num in root.findall(qn("w:num")):
            num_id = num.get(qn("w:numId"))
            abs_ref = num.find(qn("w:abstractNumId"))
            if num_id is not None and abs_ref is not None:
                abs_id = abs_ref.get(qn("w:val"))
                if abs_id in abstract_fmts:
                    num_map[num_id] = abstract_fmts[abs_id]
    except Exception:
        pass
    return num_map


def detect_table_has_header(rows: list[list[str]], tbl_elm: Any) -> bool:
    """Detect if a DOCX table has a header row via tblHeader or content heuristics."""
    if not rows:
        return False
    trs = tbl_elm.findall(qn("w:tr"))
    if trs:
        trPr = trs[0].find(qn("w:trPr"))
        if trPr is not None and trPr.find(qn("w:tblHeader")) is not None:
            return True
    if len(rows) >= 2:
        first_row = rows[0]
        second_row = rows[1]
        first_all_non_num = all(
            c and not re.fullmatch(r"[\d\.,\-\$€£%]+", c.strip()) for c in first_row
        )
        second_has_num = any(
            c and bool(re.search(r"\d", c.strip())) for c in second_row
        )
        if first_all_non_num and second_has_num:
            return True
    return False


def extract_table_rows(table: Table) -> list[list[str]]:
    """Extract table rows, expanding merged cells and flattening nested tables."""
    rows: list[list[str]] = []
    for row in table.rows:
        row_cells: list[str] = []
        for cell in row.cells:
            # Collect paragraph texts + flatten nested tables
            parts: list[str] = []
            for child in cell._tc:
                if child.tag == qn("w:p"):
                    txt, _, _, _ = extract_paragraph_text_and_metrics(child)
                    cleaned = cleanup_text(txt)
                    if cleaned:
                        parts.append(cleaned)
                elif child.tag == qn("w:tbl"):
                    nested = Table(child, cell)
                    nested_rows = extract_table_rows(nested)
                    nested_txt = render_table_text(nested_rows, has_header=False)
                    if nested_txt:
                        parts.append(nested_txt.replace("\n", "; "))
            row_cells.append(" ".join(parts))
        if any(c for c in row_cells):
            rows.append(row_cells)
    return rows


def parse_docx(path: Path) -> ParseResult:
    """Parse a DOCX file into unified Blocks, Outline, and Diagnostics."""
    try:
        doc = Document(str(path))
    except Exception as exc:
        raise ParseError("corrupt_file", f"Could not open DOCX file: {exc}") from exc

    footnotes_map = load_footnotes(path)
    num_formats = load_numbering_formats(doc)
    warnings: list[ParseWarning] = []
    images_ignored = 0

    # First pass over paragraphs to compute modal body font size if needed
    size_weights: Counter[float] = Counter()
    for p in doc.paragraphs:
        txt, runs, _, _ = extract_paragraph_text_and_metrics(p._p)
        if not txt.strip():
            continue
        for r_txt, r_size, _, _ in runs:
            if r_size is not None:
                size_weights[r_size] += len(r_txt.strip())
    body_size = size_weights.most_common(1)[0][0] if size_weights else 11.0

    blocks: list[Block] = []
    pending_footnotes: list[str] = []
    list_buffer: list[str] = []
    list_ordered: bool | None = None
    list_level: int = 1
    code_buffer: list[str] = []

    def _flush_list() -> None:
        nonlocal list_buffer, list_ordered, list_level
        if list_buffer:
            blocks.append(
                Block(
                    type="list",
                    text="\n".join(list_buffer),
                    level=list_level,
                    ordered=list_ordered,
                    items=list(list_buffer),
                    source=SourceInfo(format="docx"),
                    confidence=1.0,
                )
            )
            list_buffer = []
            list_ordered = None
            list_level = 1

    def _flush_code() -> None:
        nonlocal code_buffer
        if code_buffer:
            blocks.append(
                Block(
                    type="code",
                    text="\n".join(code_buffer),
                    source=SourceInfo(format="docx"),
                    confidence=0.95,
                )
            )
            code_buffer = []

    def _flush_footnotes() -> None:
        nonlocal pending_footnotes
        for fn_text in pending_footnotes:
            blocks.append(
                Block(
                    type="paragraph",
                    text=f"Footnote: {fn_text}",
                    source=SourceInfo(format="docx", style_name="Footnote"),
                    confidence=1.0,
                )
            )
        pending_footnotes = []

    body = doc.element.body
    for child in body:
        if child.tag == qn("w:tbl"):
            _flush_list()
            _flush_code()
            table_obj = Table(child, doc)
            rows = extract_table_rows(table_obj)
            if rows:
                has_header = detect_table_has_header(rows, child)
                blocks.append(
                    Block(
                        type="table",
                        text=render_table_text(rows, has_header),
                        rows=rows,
                        has_header=has_header,
                        source=SourceInfo(format="docx"),
                        confidence=1.0,
                    )
                )
            continue

        if child.tag != qn("w:p"):
            continue

        para = Paragraph(child, doc)
        style_name = para.style.name if para.style and para.style.name else ""
        raw_text, runs_info, fn_ids, img_cnt = extract_paragraph_text_and_metrics(child)
        images_ignored += img_cnt
        for fid in fn_ids:
            if fid in footnotes_map:
                pending_footnotes.append(footnotes_map[fid])

        cleaned = cleanup_text(raw_text, preserve_newlines=True)
        if not cleaned:
            continue

        # 1. Check code style or all-monospace runs
        all_mono = bool(runs_info) and all(r[3] for r in runs_info)
        if "code" in style_name.lower() or "source" in style_name.lower() or all_mono:
            _flush_list()
            code_buffer.append(raw_text.rstrip())
            continue
        _flush_code()

        # 2. Check heading by style or w:outlineLvl
        heading_level: int | None = None
        heading_conf = 1.0
        if style_name.lower() == "title":
            heading_level = 1
        else:
            m = _HEADING_STYLE_RE.match(style_name)
            if m:
                heading_level = min(4, max(1, int(m.group(1))))

        if heading_level is None:
            pPr = child.find(qn("w:pPr"))
            if pPr is not None:
                out_lvl = pPr.find(qn("w:outlineLvl"))
                if out_lvl is not None:
                    val = out_lvl.get(qn("w:val"))
                    if val is not None and val.isdigit():
                        lvl = int(val) + 1
                        if 1 <= lvl <= 9:
                            heading_level = min(4, lvl)

        # Fallback: size/bold heuristic if no explicit heading style
        if heading_level is None and not style_name.lower().startswith("list"):
            word_count = len(cleaned.split())
            if word_count <= 15 and not cleaned.endswith("."):
                sizes = [r[1] for r in runs_info if r[1] is not None]
                avg_size = sum(sizes) / len(sizes) if sizes else body_size
                all_bold = bool(runs_info) and all(r[2] for r in runs_info)
                num_lvl = detect_numbering_level(cleaned)
                if num_lvl is not None and (avg_size >= body_size or all_bold):
                    heading_level = num_lvl
                    heading_conf = 0.85
                elif avg_size >= body_size * 1.15:
                    heading_level = 2 if avg_size < body_size * 1.4 else 1
                    heading_conf = 0.8
                elif all_bold and word_count <= 12:
                    heading_level = 3
                    heading_conf = 0.75

        if heading_level is not None:
            _flush_list()
            _flush_footnotes()
            blocks.append(
                Block(
                    type="heading",
                    text=cleanup_text(cleaned),
                    level=heading_level,
                    source=SourceInfo(format="docx", style_name=style_name or None),
                    confidence=heading_conf,
                )
            )
            continue

        # 3. Check list (style starts with List or numPr present)
        pPr = child.find(qn("w:pPr"))
        numPr = pPr.find(qn("w:numPr")) if pPr is not None else None
        if style_name.lower().startswith("list") or numPr is not None:
            ilvl = 0
            is_ordered = False
            if numPr is not None:
                ilvl_el = numPr.find(qn("w:ilvl"))
                if ilvl_el is not None and ilvl_el.get(qn("w:val"), "").isdigit():
                    ilvl = int(ilvl_el.get(qn("w:val")))
                numId_el = numPr.find(qn("w:numId"))
                if numId_el is not None:
                    nid = numId_el.get(qn("w:val"))
                    if nid in num_formats:
                        is_ordered = num_formats[nid] != "bullet"
            if not is_ordered and ("number" in style_name.lower() or _ORDINAL_PREFIX_RE.match(cleaned)):
                is_ordered = True

            if list_buffer and list_ordered != is_ordered:
                _flush_list()
            list_ordered = is_ordered
            list_level = max(list_level, min(4, ilvl + 1))
            prefix = "  " * ilvl
            list_buffer.append(f"{prefix}{cleanup_text(cleaned)}")
            continue

        _flush_list()

        # 4. Check quote
        if style_name.lower() in ("quote", "intense quote"):
            blocks.append(
                Block(
                    type="quote",
                    text=cleanup_text(cleaned),
                    source=SourceInfo(format="docx", style_name=style_name),
                    confidence=1.0,
                )
            )
            continue

        # 5. Default paragraph
        blocks.append(
            Block(
                type="paragraph",
                text=cleanup_text(cleaned),
                source=SourceInfo(format="docx", style_name=style_name or None),
                confidence=1.0,
            )
        )

    _flush_list()
    _flush_code()
    _flush_footnotes()

    if images_ignored > 0:
        warnings.append(
            ParseWarning(
                code="images_ignored",
                message=f"Ignored {images_ignored} embedded image(s) in DOCX.",
                count=images_ignored,
            )
        )

    out_blocks, outline, warnings = postprocess_blocks(blocks, warnings)
    if not out_blocks:
        raise ParseError(
            "empty_document",
            "The uploaded DOCX file contains no extractable content.",
        )

    doc_info: dict[str, Any] = {}
    for item in outline:
        if item.level == 1:
            doc_info["title"] = item.text
            break

    return ParseResult(
        blocks=out_blocks,
        outline=outline,
        warnings=warnings,
        diagnostics={
            "block_count": len(out_blocks),
            "heading_count": len(outline),
            "images_ignored": images_ignored,
            "body_font_size": body_size,
        },
        doc_info=doc_info,
    )
