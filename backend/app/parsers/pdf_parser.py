from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pdfplumber

from app.models.schemas import Block, ParseResult, ParseWarning, SourceInfo
from app.parsers.base import (
    ParseError,
    cleanup_text,
    detect_numbering_level,
    postprocess_blocks,
    render_table_text,
)

MONOSPACE_KEYWORDS = ("mono", "courier", "consolas", "menlo", "code")
_BARE_PAGE_NUM_RE = re.compile(
    r"^\s*(?:-\s*\d+\s*-|page\s+\d+(?:\s+of\s+\d+)?|\d+(?:\s*/\s*\d+)?)\s*$",
    re.IGNORECASE,
)
_BULLET_RE = re.compile(r"^\s*([•◦▪\-\–\*·])\s+(.+)$")
_ORDINAL_RE = re.compile(r"^\s*(?:(\d+[\.\)])|(\([a-zA-Z0-9]+\))|([a-zA-Z][\.\)]))\s+(.+)$")


@dataclass
class PdfLine:
    """Intermediate representation of a text line extracted from a PDF page."""

    line_id: int
    text: str
    x0: float
    x1: float
    top: float
    bottom: float
    font_name: str
    font_size: float
    bold: bool
    is_mono: bool
    page: int


def is_monospace_font_name(font_name: str) -> bool:
    low = font_name.lower()
    return any(kw in low for kw in MONOSPACE_KEYWORDS)


def is_page_scanned(char_count: int, page_area: float, image_area: float) -> bool:
    """Detect whether a single PDF page appears to be a scanned image."""
    if char_count < 20:
        return True
    if page_area > 0 and (image_area / page_area) >= 0.70 and char_count < 50:
        return True
    return False


def is_bare_page_number(text: str) -> bool:
    return bool(_BARE_PAGE_NUM_RE.match(text.strip()))


def _detect_table_header(rows: list[list[str]]) -> bool:
    if len(rows) < 2:
        return False
    first_row = rows[0]
    second_row = rows[1]
    first_non_num = all(
        not c or not re.fullmatch(r"[\d\.,\-\$€£%]+", c.strip()) for c in first_row
    )
    second_has_num = any(c and bool(re.search(r"\d", c.strip())) for c in second_row)
    return first_non_num and second_has_num


def _clean_pdf_table_rows(raw_rows: list[list[str | None]]) -> list[list[str]]:
    cleaned: list[list[str]] = []
    for row in raw_rows:
        cells = [cleanup_text((c or "").replace("\n", " ")) for c in row]
        if any(cells):
            cleaned.append(cells)
    # Forward-fill empty first-column cells (vertical merges)
    if len(cleaned) >= 2:
        last_first = ""
        for idx, row in enumerate(cleaned):
            if idx == 0:
                last_first = row[0] if row else ""
                continue
            if row and not row[0] and last_first:
                row[0] = last_first
            elif row and row[0]:
                last_first = row[0]
    return cleaned


def extract_page_tables(
    page: Any, page_num: int
) -> tuple[list[Block], list[tuple[float, float, float, float]]]:
    """Extract tables from a PDF page (lines strategy first, text strategy fallback)."""
    found_tables = page.find_tables()
    if not found_tables:
        # Fallback to text strategy only if it yields multi-column tables with >= 2 rows
        candidates = page.find_tables(
            table_settings={"vertical_strategy": "text", "horizontal_strategy": "text"}
        )
        found_tables = [
            t
            for t in candidates
            if len(t.extract() or []) >= 2 and len((t.extract() or [[]])[0]) >= 2
        ]

    table_blocks: list[Block] = []
    bboxes: list[tuple[float, float, float, float]] = []
    for tbl in found_tables:
        raw = tbl.extract()
        if not raw:
            continue
        rows = _clean_pdf_table_rows(raw)
        if not rows or len(rows[0]) < 2:
            continue
        bbox = tuple(float(v) for v in tbl.bbox)
        bboxes.append((bbox[0], bbox[1], bbox[2], bbox[3]))
        has_header = _detect_table_header(rows)
        table_blocks.append(
            Block(
                type="table",
                text=render_table_text(rows, has_header),
                page=page_num,
                rows=rows,
                has_header=has_header,
                source=SourceInfo(
                    format="pdf",
                    page=page_num,
                    bbox=(bbox[0], bbox[1], bbox[2], bbox[3]),
                ),
                confidence=0.95,
            )
        )
    return table_blocks, bboxes


def filter_words_outside_tables(
    words: list[dict[str, Any]],
    table_bboxes: list[tuple[float, float, float, float]],
) -> list[dict[str, Any]]:
    """Exclude words whose center falls inside any detected table bbox."""
    if not table_bboxes:
        return words
    kept: list[dict[str, Any]] = []
    for w in words:
        cx = (float(w["x0"]) + float(w["x1"])) / 2.0
        cy = (float(w["top"]) + float(w["bottom"])) / 2.0
        inside = any(
            (bx0 - 2.0) <= cx <= (bx1 + 2.0) and (btop - 2.0) <= cy <= (bbot + 2.0)
            for bx0, btop, bx1, bbot in table_bboxes
        )
        if not inside:
            kept.append(w)
    return kept


def group_words_into_lines(
    words: list[dict[str, Any]],
    page_num: int,
    start_line_id: int = 0,
) -> list[PdfLine]:
    """Group pdfplumber words (with extra_attrs fontname, size) into sorted lines."""
    if not words:
        return []
    sorted_words = sorted(words, key=lambda w: (float(w["top"]), float(w["x0"])))
    line_groups: list[list[dict[str, Any]]] = []

    for w in sorted_words:
        w_size = float(w.get("size") or 10.0)
        tol = max(2.0, 0.3 * w_size)
        w_mid_y = (float(w["top"]) + float(w["bottom"])) / 2.0
        placed = False
        for grp in reversed(line_groups[-5:]):
            g_mid_y = sum((float(x["top"]) + float(x["bottom"])) / 2.0 for x in grp) / len(grp)
            if abs(w_mid_y - g_mid_y) <= tol:
                grp.append(w)
                placed = True
                break
        if not placed:
            line_groups.append([w])

    lines: list[PdfLine] = []
    lid = start_line_id
    for grp in line_groups:
        grp.sort(key=lambda w: float(w["x0"]))
        text = cleanup_text(" ".join(str(w["text"]) for w in grp))
        if not text:
            continue
        sizes = [float(w.get("size") or 10.0) for w in grp]
        font_names = [str(w.get("fontname") or "") for w in grp]
        avg_size = round(sum(sizes) / len(sizes), 1)
        dominant_font = Counter(font_names).most_common(1)[0][0]
        bold_chars = sum(
            len(str(w["text"]))
            for w in grp
            if "bold" in str(w.get("fontname") or "").lower()
            or "black" in str(w.get("fontname") or "").lower()
        )
        total_chars = sum(len(str(w["text"])) for w in grp) or 1
        is_bold = (bold_chars / total_chars) >= 0.6
        is_mono = is_monospace_font_name(dominant_font)
        lines.append(
            PdfLine(
                line_id=lid,
                text=text,
                x0=min(float(w["x0"]) for w in grp),
                x1=max(float(w["x1"]) for w in grp),
                top=min(float(w["top"]) for w in grp),
                bottom=max(float(w["bottom"]) for w in grp),
                font_name=dominant_font,
                font_size=avg_size,
                bold=is_bold,
                is_mono=is_mono,
                page=page_num,
            )
        )
        lid += 1

    lines.sort(key=lambda ln: (ln.top, ln.x0))
    return lines


def detect_and_order_columns(
    lines: list[PdfLine],
    page_width: float,
) -> tuple[list[PdfLine], bool]:
    """Detect two-column layout and reorder left-then-right, or warn if uncertain."""
    if len(lines) < 6 or page_width <= 0:
        return lines, False

    mid_x = page_width / 2.0
    left_lines = [ln for ln in lines if ln.x1 <= mid_x + 10.0]
    right_lines = [ln for ln in lines if ln.x0 >= mid_x - 10.0 and ln not in left_lines]
    spanning_lines = [ln for ln in lines if ln not in left_lines and ln not in right_lines]

    if len(left_lines) >= 3 and len(right_lines) >= 3:
        max_left_x1 = max(ln.x1 for ln in left_lines)
        min_right_x0 = min(ln.x0 for ln in right_lines)
        gutter = min_right_x0 - max_left_x1
        if gutter >= 10.0 and len(spanning_lines) <= max(2, len(lines) // 5):
            # Reorder: spanning top lines (like title), then left col, then right col
            top_spanning = [ln for ln in spanning_lines if ln.top < min(left_lines[0].top, right_lines[0].top)]
            other_spanning = [ln for ln in spanning_lines if ln not in top_spanning]
            ordered = (
                sorted(top_spanning, key=lambda ln: ln.top)
                + sorted(left_lines, key=lambda ln: ln.top)
                + sorted(right_lines, key=lambda ln: ln.top)
                + sorted(other_spanning, key=lambda ln: ln.top)
            )
            return ordered, False
        if len(spanning_lines) > 2:
            return lines, True
    return lines, False


def _normalize_hf_text(text: str) -> str:
    return re.sub(r"\d+", "#", text.strip().lower())


def detect_repeating_headers_footers(pages_lines: list[list[PdfLine]]) -> set[tuple[str, int]]:
    """Identify (normalized_text, y_bucket) pairs repeating on >= 30% of pages."""
    total_pages = len(pages_lines)
    if total_pages < 3:
        return set()
    counts: Counter[tuple[str, int]] = Counter()
    for page_lines in pages_lines:
        seen_on_page: set[tuple[str, int]] = set()
        for ln in page_lines:
            key = (_normalize_hf_text(ln.text), round(ln.top / 20.0))
            seen_on_page.add(key)
        for key in seen_on_page:
            counts[key] += 1

    threshold = max(2, int(total_pages * 0.30 + 0.999))
    return {key for key, cnt in counts.items() if cnt >= threshold}


def dehyphenate_lines(lines: list[PdfLine]) -> list[PdfLine]:
    """Join hyphenated line breaks when next line starts lowercase and token has no digits."""
    if len(lines) < 2:
        return lines
    out: list[PdfLine] = []
    i = 0
    while i < len(lines):
        curr = lines[i]
        if (
            i + 1 < len(lines)
            and curr.page == lines[i + 1].page
            and not curr.is_mono
            and curr.text.endswith("-")
            and not curr.text.endswith("--")
            and not curr.text.endswith(" -")
        ):
            nxt = lines[i + 1]
            nxt_stripped = nxt.text.lstrip()
            if nxt_stripped and nxt_stripped[0].islower():
                last_word = curr.text.rsplit(None, 1)[-1][:-1]
                first_word = nxt_stripped.split(None, 1)[0]
                joined_token = last_word + first_word
                if not any(ch.isdigit() for ch in joined_token):
                    rest_next = nxt_stripped[len(first_word) :].lstrip()
                    new_curr_text = curr.text[:-1] + first_word
                    curr = PdfLine(
                        line_id=curr.line_id,
                        text=new_curr_text,
                        x0=curr.x0,
                        x1=curr.x1,
                        top=curr.top,
                        bottom=curr.bottom,
                        font_name=curr.font_name,
                        font_size=curr.font_size,
                        bold=curr.bold,
                        is_mono=curr.is_mono,
                        page=curr.page,
                    )
                    if not rest_next:
                        out.append(curr)
                        i += 2
                        continue
                    lines[i + 1] = PdfLine(
                        line_id=nxt.line_id,
                        text=rest_next,
                        x0=nxt.x0,
                        x1=nxt.x1,
                        top=nxt.top,
                        bottom=nxt.bottom,
                        font_name=nxt.font_name,
                        font_size=nxt.font_size,
                        bold=nxt.bold,
                        is_mono=nxt.is_mono,
                        page=nxt.page,
                    )
        out.append(curr)
        i += 1
    return out


def detect_list_item(text: str) -> tuple[bool, bool, str]:
    """Check if a line starts a list item; returns (is_item, ordered, item_text)."""
    m_bul = _BULLET_RE.match(text)
    if m_bul:
        return True, False, m_bul.group(2).strip()
    m_ord = _ORDINAL_RE.match(text)
    if m_ord:
        return True, True, m_ord.group(4).strip()
    return False, False, text


def compute_body_font_size(all_lines: list[PdfLine]) -> float:
    """Modal font size weighted by character count across the document."""
    weights: Counter[float] = Counter()
    for ln in all_lines:
        if ln.is_mono:
            continue
        rounded = round(ln.font_size * 2.0) / 2.0
        weights[rounded] += len(ln.text)
    if not weights:
        return 11.0
    return weights.most_common(1)[0][0]


def classify_heading_candidate(line: PdfLine, body_size: float) -> tuple[bool, float]:
    """Determine whether a PDF line is a heading candidate and its confidence."""
    if line.is_mono or is_bare_page_number(line.text):
        return False, 0.0
    if _BULLET_RE.match(line.text):
        return False, 0.0
    words = line.text.split()
    if len(words) > 20 or len(words) == 0:
        return False, 0.0

    if line.font_size >= body_size * 1.15:
        return True, 0.95
    if line.bold and len(words) <= 12 and not line.text.rstrip().endswith("."):
        return True, 0.85

    is_list, _, _ = detect_list_item(line.text)
    if is_list:
        return False, 0.0

    if (
        line.text.isupper()
        and len(words) <= 8
        and any(c.isalpha() for c in line.text)
        and not line.text.rstrip().endswith(".")
    ):
        return True, 0.50
    return False, 0.0


def assign_heading_levels(
    all_lines: list[PdfLine],
    body_size: float,
    warnings: list[ParseWarning],
) -> dict[int, tuple[int, float]]:
    """Assign H1..H4 levels to heading candidates, with numbering override & fallback."""
    candidates: list[tuple[PdfLine, float]] = []
    for ln in all_lines:
        is_cand, conf = classify_heading_candidate(ln, body_size)
        if is_cand:
            candidates.append((ln, conf))

    if len(candidates) < 2:
        warnings.append(
            ParseWarning(
                code="no_headings_detected",
                message="Fewer than 2 heading candidates detected; chunking by paragraph.",
            )
        )
        return {}

    size_based_sizes = sorted(
        {
            round(ln.font_size * 2.0) / 2.0
            for ln, _ in candidates
            if ln.font_size >= body_size * 1.15
        },
        reverse=True,
    )
    size_to_level: dict[float, int] = {
        sz: min(4, idx + 1) for idx, sz in enumerate(size_based_sizes)
    }
    smallest_size_level = max(size_to_level.values()) if size_to_level else 1

    # Largest-size line on page 1 is doc_title (level 1)
    page1_lines = [ln for ln in all_lines if ln.page == 1]
    page1_title_id: int | None = None
    if page1_lines:
        max_p1_size = max(ln.font_size for ln in page1_lines)
        if max_p1_size >= body_size * 1.15:
            for ln in page1_lines:
                if ln.font_size == max_p1_size:
                    page1_title_id = ln.line_id
                    break

    assigned: dict[int, tuple[int, float]] = {}
    for ln, conf in candidates:
        rounded_sz = round(ln.font_size * 2.0) / 2.0
        if ln.line_id == page1_title_id:
            level = 1
        elif rounded_sz in size_to_level:
            level = size_to_level[rounded_sz]
        else:
            level = min(4, smallest_size_level + 1)

        num_lvl = detect_numbering_level(ln.text)
        if num_lvl is not None:
            level = num_lvl

        assigned[ln.line_id] = (level, conf)

    return assigned


def assemble_page_blocks(
    lines: list[PdfLine],
    heading_map: dict[int, tuple[int, float]],
    page_num: int,
) -> list[Block]:
    """Assemble sorted PdfLines on a page into heading, code, list, and paragraph Blocks."""
    if not lines:
        return []

    gaps = [
        lines[i + 1].top - lines[i].bottom
        for i in range(len(lines) - 1)
        if lines[i + 1].top >= lines[i].bottom
    ]
    median_gap = sorted(gaps)[len(gaps) // 2] if gaps else 4.0
    median_gap = max(2.0, median_gap)
    widths = [ln.x1 - ln.x0 for ln in lines if not ln.is_mono]
    typical_width = sorted(widths)[int(len(widths) * 0.8)] if widths else 400.0

    blocks: list[Block] = []
    i = 0
    n = len(lines)

    while i < n:
        ln = lines[i]

        # 1. Heading
        if ln.line_id in heading_map:
            lvl, conf = heading_map[ln.line_id]
            blocks.append(
                Block(
                    type="heading",
                    text=ln.text,
                    level=lvl,
                    page=page_num,
                    source=SourceInfo(format="pdf", page=page_num),
                    confidence=conf,
                )
            )
            i += 1
            continue

        # 2. Monospace code run
        if ln.is_mono:
            code_lines: list[PdfLine] = [ln]
            i += 1
            while i < n and lines[i].is_mono and lines[i].line_id not in heading_map:
                code_lines.append(lines[i])
                i += 1
            min_x0 = min(cl.x0 for cl in code_lines)
            rendered = []
            for cl in code_lines:
                char_w = max(4.0, cl.font_size * 0.6)
                indent_spaces = max(0, round((cl.x0 - min_x0) / char_w))
                rendered.append((" " * indent_spaces) + cl.text)
            blocks.append(
                Block(
                    type="code",
                    text="\n".join(rendered),
                    page=page_num,
                    source=SourceInfo(format="pdf", page=page_num),
                    confidence=0.9,
                )
            )
            continue

        # 3. List
        is_item, ordered, item_text = detect_list_item(ln.text)
        if is_item:
            items: list[str] = [item_text]
            base_x0 = ln.x0
            max_depth = 1
            i += 1
            while i < n:
                nxt = lines[i]
                if nxt.line_id in heading_map or nxt.is_mono:
                    break
                nxt_is_item, nxt_ordered, nxt_text = detect_list_item(nxt.text)
                if nxt_is_item:
                    if nxt_ordered != ordered:
                        break
                    depth = 1 + max(0, round((nxt.x0 - base_x0) / 14.0))
                    max_depth = max(max_depth, min(4, depth))
                    prefix = "  " * (min(4, depth) - 1)
                    items.append(f"{prefix}{nxt_text}")
                    i += 1
                elif nxt.x0 >= base_x0 + 8.0 and (nxt.top - lines[i - 1].bottom) <= median_gap * 1.5:
                    # Continuation line of previous list item
                    items[-1] = f"{items[-1]} {nxt.text}"
                    i += 1
                else:
                    break
            blocks.append(
                Block(
                    type="list",
                    text="\n".join(items),
                    level=max_depth,
                    page=page_num,
                    ordered=ordered,
                    items=items,
                    source=SourceInfo(format="pdf", page=page_num),
                    confidence=0.9,
                )
            )
            continue

        # 4. Paragraph assembly
        para_lines: list[PdfLine] = [ln]
        i += 1
        while i < n:
            prev = para_lines[-1]
            nxt = lines[i]
            if nxt.line_id in heading_map or nxt.is_mono:
                break
            nxt_is_item, _, _ = detect_list_item(nxt.text)
            if nxt_is_item:
                break
            v_gap = nxt.top - prev.bottom
            if v_gap > median_gap * 1.5:
                break
            if abs(nxt.x0 - prev.x0) > max(12.0, prev.font_size):
                break
            prev_width = prev.x1 - prev.x0
            if (
                prev.text.rstrip().endswith((".", "!", "?"))
                and prev_width < typical_width * 0.75
            ):
                break
            para_lines.append(nxt)
            i += 1

        blocks.append(
            Block(
                type="paragraph",
                text=" ".join(pl.text for pl in para_lines),
                page=page_num,
                source=SourceInfo(format="pdf", page=page_num),
                confidence=1.0,
            )
        )

    return blocks


def merge_cross_page_continuations(
    blocks: list[Block], warnings: list[ParseWarning]
) -> list[Block]:
    """Merge paragraphs or tables split across consecutive pages."""
    if not blocks:
        return blocks
    merged: list[Block] = []
    table_merged = False

    for blk in blocks:
        if merged:
            prev = merged[-1]
            # Table continuation across pages
            if (
                prev.type == "table"
                and blk.type == "table"
                and prev.rows
                and blk.rows
                and len(prev.rows[0]) == len(blk.rows[0])
                and prev.page is not None
                and blk.page is not None
                and blk.page == prev.page + 1
            ):
                new_rows = list(prev.rows)
                add_rows = list(blk.rows)
                if prev.has_header and add_rows and add_rows[0] == prev.rows[0]:
                    add_rows = add_rows[1:]
                new_rows.extend(add_rows)
                merged[-1] = prev.model_copy(
                    update={
                        "rows": new_rows,
                        "text": render_table_text(new_rows, prev.has_header),
                    }
                )
                table_merged = True
                continue

        merged.append(blk)

    if table_merged:
        warnings.append(
            ParseWarning(
                code="table_merge_applied",
                message="Merged a table that continued across consecutive pages.",
            )
        )
    return merged


def parse_pdf(path: Path, max_pages: int = 50) -> ParseResult:
    """Parse a digital PDF one page at a time into unified Blocks, Outline, and Diagnostics."""
    try:
        pdf_ctx = pdfplumber.open(str(path))
    except Exception as exc:
        msg = str(exc).lower()
        if "password" in msg or "encrypt" in msg:
            raise ParseError("encrypted_file", "Encrypted or password-protected PDFs are not supported.") from exc
        raise ParseError("corrupt_file", f"Could not open PDF file: {exc}") from exc

    warnings: list[ParseWarning] = []
    scanned_pages = 0
    multicolumn_warned = False
    pages_lines: list[list[PdfLine]] = []
    page_tables: dict[int, list[Block]] = {}
    total_pages = 0
    next_line_id = 0

    try:
        with pdf_ctx as pdf:
            total_pages = len(pdf.pages)
            if total_pages == 0:
                raise ParseError("empty_document", "The uploaded PDF has 0 pages.")
            if total_pages > max_pages:
                raise ParseError(
                    "too_many_pages",
                    f"PDF has {total_pages} pages, exceeding the limit of {max_pages} pages.",
                )

            for idx, page in enumerate(pdf.pages, start=1):
                try:
                    raw_text = page.extract_text() or ""
                    char_count = len(raw_text.strip())
                    page_area = float(page.width) * float(page.height)
                    image_area = sum(
                        float(img.get("width", 0)) * float(img.get("height", 0))
                        for img in (page.images or [])
                    )
                    if is_page_scanned(char_count, page_area, image_area):
                        scanned_pages += 1

                    tables, bboxes = extract_page_tables(page, idx)
                    page_tables[idx] = tables

                    words = page.extract_words(extra_attrs=["fontname", "size"]) or []
                    words = filter_words_outside_tables(words, bboxes)
                    lines = group_words_into_lines(words, idx, start_line_id=next_line_id)
                    next_line_id += len(lines) + 1

                    ordered_lines, possible_multi = detect_and_order_columns(
                        lines, float(page.width)
                    )
                    if possible_multi and not multicolumn_warned:
                        warnings.append(
                            ParseWarning(
                                code="possible_multicolumn",
                                message="Possible multi-column layout detected; kept single-column order.",
                                page=idx,
                            )
                        )
                        multicolumn_warned = True

                    pages_lines.append(ordered_lines)
                finally:
                    page.flush_cache()
    except ParseError:
        raise
    except Exception as exc:
        msg = str(exc).lower()
        if "password" in msg or "encrypt" in msg:
            raise ParseError("encrypted_file", "Encrypted or password-protected PDFs are not supported.") from exc
        raise ParseError("corrupt_file", f"Failed while reading PDF: {exc}") from exc

    if scanned_pages > 0:
        warnings.append(
            ParseWarning(
                code="scanned_pages",
                message=f"Detected {scanned_pages} page(s) with little or no extractable text.",
                count=scanned_pages,
            )
        )
    if total_pages > 0 and (scanned_pages / total_pages) >= 0.5:
        raise ParseError(
            "scanned_pdf",
            f"PDF appears to be scanned ({scanned_pages} of {total_pages} pages lack extractable text).",
        )

    # Header/footer removal across pages
    hf_keys = detect_repeating_headers_footers(pages_lines)
    hf_removed = 0
    filtered_pages_lines: list[list[PdfLine]] = []
    for p_lines in pages_lines:
        kept: list[PdfLine] = []
        for ln in p_lines:
            key = (_normalize_hf_text(ln.text), round(ln.top / 20.0))
            if key in hf_keys or is_bare_page_number(ln.text):
                hf_removed += 1
                continue
            kept.append(ln)
        kept = dehyphenate_lines(kept)
        filtered_pages_lines.append(kept)

    if hf_removed > 0:
        warnings.append(
            ParseWarning(
                code="header_footer_removed",
                message=f"Removed {hf_removed} repeating header/footer or page-number line(s).",
                count=hf_removed,
            )
        )

    all_lines = [ln for p_lines in filtered_pages_lines for ln in p_lines]
    body_size = compute_body_font_size(all_lines)
    heading_map = assign_heading_levels(all_lines, body_size, warnings)

    all_blocks: list[Block] = []
    for p_idx, p_lines in enumerate(filtered_pages_lines, start=1):
        p_blocks = assemble_page_blocks(p_lines, heading_map, p_idx)
        # Interleave tables by vertical position if needed; append page tables after page text
        # (or interleave by top coordinate)
        tbls = page_tables.get(p_idx, [])
        all_blocks.extend(p_blocks)
        all_blocks.extend(tbls)

    all_blocks = merge_cross_page_continuations(all_blocks, warnings)
    out_blocks, outline, warnings = postprocess_blocks(all_blocks, warnings)

    if not out_blocks:
        raise ParseError("empty_document", "The uploaded PDF contains no extractable content.")

    doc_info: dict[str, Any] = {"pages": total_pages}
    for item in outline:
        if item.level == 1:
            doc_info["title"] = item.text
            break

    return ParseResult(
        blocks=out_blocks,
        outline=outline,
        warnings=warnings,
        diagnostics={
            "pages": total_pages,
            "scanned_pages": scanned_pages,
            "header_footer_removed": hf_removed,
            "body_font_size": body_size,
            "block_count": len(out_blocks),
            "heading_count": len(outline),
        },
        doc_info=doc_info,
    )
