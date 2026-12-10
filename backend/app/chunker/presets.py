from __future__ import annotations

from app.models.schemas import DocType, PresetInfo

PRESETS: dict[DocType, PresetInfo] = {
    "catalogue": PresetInfo(
        name="catalogue",
        label="Catalogue",
        description=(
            "Product lists, price sheets, and SKU tables. "
            "Chunks by product row group or lowest-level product heading."
        ),
        unit="row_group",
        recommended_max_tokens=250,
        recommended_overlap_tokens=0,
        min_tokens=40,
        table_mode="repeat_header",
        keep_code_whole=False,
        extractors=["sku", "price", "currency", "category"],
        note="Overlap is rarely useful for catalogues (one product = one chunk).",
    ),
    "policy": PresetInfo(
        name="policy",
        label="Policy / Handbook",
        description=(
            "HR policies, compliance manuals, and legal handbooks. "
            "Keeps numbered clauses, definitions, and inline tables together."
        ),
        unit="section",
        recommended_max_tokens=500,
        recommended_overlap_tokens=50,
        min_tokens=80,
        table_mode="inline",
        keep_code_whole=False,
        extractors=["section_number", "effective_date"],
        note=None,
    ),
    "api_docs": PresetInfo(
        name="api_docs",
        label="API / Technical Docs",
        description=(
            "REST references, SDK guides, and endpoint specifications. "
            "Keeps endpoint headings, parameter tables, and code examples together."
        ),
        unit="endpoint_section",
        recommended_max_tokens=400,
        recommended_overlap_tokens=40,
        min_tokens=60,
        table_mode="inline",
        keep_code_whole=True,
        extractors=["http_method", "path", "version", "has_code", "code_lang"],
        note=None,
    ),
}
