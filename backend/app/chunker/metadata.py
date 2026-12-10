from __future__ import annotations

import re
from collections.abc import Callable
from datetime import datetime
from typing import Any

from app.models.schemas import Block

ExtractorFn = Callable[[str, list[str], list[Block], dict[str, Any]], dict[str, Any] | None]

_SKU_COL_NAMES = {"sku", "item", "code", "part", "model", "article"}
_SKU_LABEL_RE = re.compile(
    r"(?:sku|item\s*#?|part\s*(?:no\.?|#)|model\s*#?|article\s*#?)\s*[:#\-]?\s*"
    r"([A-Za-z0-9][A-Za-z0-9\-/]{2,18}[A-Za-z0-9])",
    re.IGNORECASE,
)

_PRICE_COL_NAMES = {"price", "cost", "amount", "msrp"}
_CURRENCY_SYMBOL_TO_ISO = {
    "$": "USD",
    "€": "EUR",
    "£": "GBP",
    "د.إ": "AED",
}
_PRICE_RE = re.compile(
    r"(?:(?P<prefix>USD|EUR|GBP|AED|د\.إ|\$|€|£)\s*(?P<num1>\d[\d,\.]*))"
    r"|(?:(?P<num2>\d[\d,\.]*)\s*(?P<suffix>USD|EUR|GBP|AED|د\.إ|\$|€|£))",
    re.IGNORECASE,
)

_SECTION_NUM_RE = re.compile(
    r"^\s*(?:(?:Section|Article|Chapter|Appendix)\s+)?([A-Z]|\d+(?:\.\d+)*|[IVXLCDM]+)\b",
    re.IGNORECASE,
)

_EFFECTIVE_TRIGGER_RE = re.compile(
    r"(?:effective\s*date|effective|last\s*updated|revised|version\s*date)",
    re.IGNORECASE,
)
_DATE_CANDIDATE_RE = re.compile(
    r"(\d{4}-\d{2}-\d{2}|"
    r"\d{1,2}[/\-]\d{1,2}[/\-]\d{2,4}|"
    r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.?\s+\d{1,2},?\s+\d{4}|"
    r"\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.?,?\s+\d{4})",
    re.IGNORECASE,
)

_HTTP_ENDPOINT_RE = re.compile(
    r"\b(GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)\s+(/[^\s\)\],\"']*)",
)
_VERSION_RE = re.compile(r"\bv(\d+(?:\.\d+)*)\b", re.IGNORECASE)
_SEMVER_RE = re.compile(r"\b(\d+\.\d+(?:\.\d+)?)\b")


def _parse_number(raw: str) -> float | None:
    s = raw.strip()
    if not s or not any(c.isdigit() for c in s):
        return None
    # Handle decimal comma like 12,50 vs thousands separator 1,250.00
    if "," in s and "." in s:
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif "," in s:
        parts = s.split(",")
        if len(parts[-1]) == 2:
            s = s.replace(",", ".")
        else:
            s = s.replace(",", "")
    try:
        return float(s)
    except ValueError:
        return None


def _parse_iso_date(raw: str) -> str | None:
    cleaned = re.sub(r"(\d+)(st|nd|rd|th)\b", r"\1", raw.strip(), flags=re.IGNORECASE)
    cleaned = cleaned.replace("Sept ", "Sep ").replace("sept ", "Sep ")
    formats = (
        "%Y-%m-%d",
        "%m/%d/%Y",
        "%d/%m/%Y",
        "%m-%d-%Y",
        "%d-%m-%Y",
        "%m/%d/%y",
        "%b %d, %Y",
        "%b %d %Y",
        "%B %d, %Y",
        "%B %d %Y",
        "%b. %d, %Y",
        "%d %b %Y",
        "%d %B %Y",
        "%d %b, %Y",
        "%d %B, %Y",
    )
    for fmt in formats:
        try:
            dt = datetime.strptime(cleaned, fmt)
            return dt.date().isoformat()
        except ValueError:
            continue
    return None


def extract_sku(
    chunk_text: str,
    heading_path: list[str],
    blocks: list[Block],
    doc_info: dict[str, Any],
) -> dict[str, Any] | None:
    """Extract SKU from a matching table column or labeled alphanumeric code."""
    for blk in blocks:
        if blk.type == "table" and blk.rows and len(blk.rows) >= 2 and blk.has_header:
            headers = [h.strip().lower() for h in blk.rows[0]]
            for idx, h in enumerate(headers):
                if any(col == h or col in h.split() for col in _SKU_COL_NAMES):
                    for row in blk.rows[1:]:
                        if idx < len(row) and row[idx].strip():
                            return {"sku": row[idx].strip().upper()}

    for match in _SKU_LABEL_RE.finditer(chunk_text):
        cand = match.group(1).strip().upper()
        if 4 <= len(cand) <= 20 and any(c.isdigit() for c in cand) and any(c.isalpha() for c in cand):
            return {"sku": cand}
    return None


def _extract_prices_and_currencies(
    chunk_text: str, blocks: list[Block]
) -> tuple[list[float], list[str]]:
    prices: list[float] = []
    currencies: list[str] = []

    for m in _PRICE_RE.finditer(chunk_text):
        raw_num = m.group("num1") or m.group("num2")
        raw_cur = (m.group("prefix") or m.group("suffix") or "").strip()
        if raw_num:
            val = _parse_number(raw_num)
            if val is not None:
                prices.append(val)
                if raw_cur:
                    iso = _CURRENCY_SYMBOL_TO_ISO.get(raw_cur, raw_cur.upper())
                    currencies.append(iso)

    # Also check table price columns if regex didn't catch bare numbers in a Price column
    if not prices:
        for blk in blocks:
            if blk.type == "table" and blk.rows and len(blk.rows) >= 2 and blk.has_header:
                headers = [h.strip().lower() for h in blk.rows[0]]
                for idx, h in enumerate(headers):
                    if any(col == h or col in h.split() for col in _PRICE_COL_NAMES):
                        for row in blk.rows[1:]:
                            if idx < len(row):
                                val = _parse_number(row[idx])
                                if val is not None:
                                    prices.append(val)
    return prices, currencies


def extract_price(
    chunk_text: str,
    heading_path: list[str],
    blocks: list[Block],
    doc_info: dict[str, Any],
) -> dict[str, Any] | None:
    """Extract numeric price(s), storing the lowest as `price` and all in `prices` if multiple."""
    prices, _ = _extract_prices_and_currencies(chunk_text, blocks)
    if not prices:
        return None
    if len(prices) == 1:
        return {"price": prices[0]}
    return {"price": min(prices), "prices": prices}


def extract_currency(
    chunk_text: str,
    heading_path: list[str],
    blocks: list[Block],
    doc_info: dict[str, Any],
) -> dict[str, Any] | None:
    """Extract ISO currency code (or symbol as written) found with a price."""
    _, currencies = _extract_prices_and_currencies(chunk_text, blocks)
    if not currencies:
        return None
    return {"currency": currencies[0]}


def extract_category(
    chunk_text: str,
    heading_path: list[str],
    blocks: list[Block],
    doc_info: dict[str, Any],
) -> dict[str, Any] | None:
    """Extract category from nearest parent heading or a 'Category' table column."""
    if len(heading_path) >= 2:
        parent = heading_path[-2].strip()
        if parent and parent.lower() != "document":
            return {"category": parent}
    for blk in blocks:
        if blk.type == "table" and blk.rows and len(blk.rows) >= 2 and blk.has_header:
            headers = [h.strip().lower() for h in blk.rows[0]]
            for idx, h in enumerate(headers):
                if h == "category":
                    for row in blk.rows[1:]:
                        if idx < len(row) and row[idx].strip():
                            return {"category": row[idx].strip()}
    return None


def extract_section_number(
    chunk_text: str,
    heading_path: list[str],
    blocks: list[Block],
    doc_info: dict[str, Any],
) -> dict[str, Any] | None:
    """Extract leading section numbering from the current section heading."""
    if not heading_path:
        return None
    heading = heading_path[-1].strip()
    m = _SECTION_NUM_RE.match(heading)
    if not m:
        return None
    token = m.group(1).strip()
    # Avoid matching ordinary words like "A" unless preceded by Appendix/Section
    if len(token) == 1 and token.isalpha() and not heading.lower().startswith(
        ("section ", "article ", "chapter ", "appendix ")
    ):
        return None
    if token.isdigit() and int(token) > 100:
        return None
    return {"section_number": token}


def find_document_effective_date(doc_info: dict[str, Any], first_page_text: str) -> str | None:
    """Find document-level effective date from front matter or within 80 chars of trigger."""
    for key in ("effective_date", "date"):
        if key in doc_info and doc_info[key]:
            iso = _parse_iso_date(str(doc_info[key]))
            if iso:
                return iso

    for trig in _EFFECTIVE_TRIGGER_RE.finditer(first_page_text):
        window = first_page_text[trig.end() : trig.end() + 80]
        dm = _DATE_CANDIDATE_RE.search(window)
        if dm:
            iso = _parse_iso_date(dm.group(1))
            if iso:
                return iso
    return None


def extract_effective_date(
    chunk_text: str,
    heading_path: list[str],
    blocks: list[Block],
    doc_info: dict[str, Any],
) -> dict[str, Any] | None:
    """Apply document-level effective_date if present in doc_info."""
    eff = doc_info.get("_resolved_effective_date")
    if eff:
        return {"effective_date": eff}
    return None


def _find_method_and_path(chunk_text: str, heading_path: list[str]) -> tuple[str, str] | None:
    for h in reversed(heading_path):
        m = _HTTP_ENDPOINT_RE.search(h)
        if m:
            return m.group(1).upper(), m.group(2)
    m = _HTTP_ENDPOINT_RE.search(chunk_text)
    if m:
        return m.group(1).upper(), m.group(2)
    return None


def extract_http_method(
    chunk_text: str,
    heading_path: list[str],
    blocks: list[Block],
    doc_info: dict[str, Any],
) -> dict[str, Any] | None:
    res = _find_method_and_path(chunk_text, heading_path)
    if res:
        return {"http_method": res[0]}
    return None


def extract_path(
    chunk_text: str,
    heading_path: list[str],
    blocks: list[Block],
    doc_info: dict[str, Any],
) -> dict[str, Any] | None:
    res = _find_method_and_path(chunk_text, heading_path)
    if res:
        return {"path": res[1]}
    return None


def extract_version(
    chunk_text: str,
    heading_path: list[str],
    blocks: list[Block],
    doc_info: dict[str, Any],
) -> dict[str, Any] | None:
    mp = _find_method_and_path(chunk_text, heading_path)
    if mp:
        vm = _VERSION_RE.search(mp[1])
        if vm:
            return {"version": f"v{vm.group(1)}"}
    for h in reversed(heading_path):
        vm = _VERSION_RE.search(h)
        if vm:
            return {"version": f"v{vm.group(1)}"}
    for key in ("version", "title"):
        val = str(doc_info.get(key) or "")
        vm = _VERSION_RE.search(val)
        if vm:
            return {"version": f"v{vm.group(1)}"}
        sm = _SEMVER_RE.search(val)
        if sm and key == "version":
            return {"version": sm.group(1)}
    return None


def extract_has_code(
    chunk_text: str,
    heading_path: list[str],
    blocks: list[Block],
    doc_info: dict[str, Any],
) -> dict[str, Any] | None:
    if any(b.type == "code" for b in blocks):
        return {"has_code": True}
    return None


def _guess_code_lang(code_text: str) -> str | None:
    low = code_text.strip().lower()
    if not low:
        return None
    if low.startswith(("curl ", "wget ", "$ curl", "#!/bin/bash", "#!/bin/sh")):
        return "bash"
    if (low.startswith("{") and low.endswith("}")) or (low.startswith("[") and low.endswith("]")):
        if '"' in low and ":" in low:
            return "json"
    if re.search(r"^\s*(?:def |import |from .+ import )", code_text, re.MULTILINE):
        return "python"
    if re.search(r"^\s*(?:const |let |async function |await fetch\()", code_text, re.MULTILINE):
        return "javascript"
    return None


def extract_code_lang(
    chunk_text: str,
    heading_path: list[str],
    blocks: list[Block],
    doc_info: dict[str, Any],
) -> dict[str, Any] | None:
    for blk in blocks:
        if blk.type == "code":
            if blk.lang:
                return {"code_lang": blk.lang.lower()}
            guessed = _guess_code_lang(blk.text)
            if guessed:
                return {"code_lang": guessed}
    return None


EXTRACTORS: dict[str, ExtractorFn] = {
    "sku": extract_sku,
    "price": extract_price,
    "currency": extract_currency,
    "category": extract_category,
    "section_number": extract_section_number,
    "effective_date": extract_effective_date,
    "http_method": extract_http_method,
    "path": extract_path,
    "version": extract_version,
    "has_code": extract_has_code,
    "code_lang": extract_code_lang,
}
