import React, { useEffect, useState } from "react";

interface InspectResult {
  doc_id: string;
  page_count: number;
  file_size: number;
  filename: string;
}

interface DoclingChunk {
  id: string;
  doc_id: string;
  chunk_index: number;
  display_text: string;
  embed_text: string;
  headings: string[];
  page_numbers: number[];
  source_range: number[];
  parser: "docling" | "rules";
}

interface EvalStats {
  chunk_count: number;
  token_p50: number;
  token_p95: number;
  chunks_over_max_tokens: number;
  pct_with_page_numbers: number;
  pct_with_headings: number;
}

interface WarningItem {
  code: string;
  message: string;
}

interface ChunkApiResponse {
  chunks: DoclingChunk[];
  stats: EvalStats;
  warnings: WarningItem[];
}

export const DoclingDemo: React.FC = () => {
  const [ready, setReady] = useState(false);
  const [inspect, setInspect] = useState<InspectResult | null>(null);
  const [pageStart, setPageStart] = useState(1);
  const [pageEnd, setPageEnd] = useState(1);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<ChunkApiResponse | null>(null);

  useEffect(() => {
    let active = true;
    const poll = async () => {
      try {
        const res = await fetch("/health/ready");
        if (active && res.ok) {
          setReady(true);
          return;
        }
      } catch {
        // ignore while warming up
      }
      if (active) setTimeout(poll, 2000);
    };
    void poll();
    return () => {
      active = false;
    };
  }, []);

  const handleUpload = async (file: File) => {
    setError(null);
    setResult(null);
    setLoading(true);
    try {
      const form = new FormData();
      form.append("file", file);
      const res = await fetch("/documents/inspect", { method: "POST", body: form });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Inspect failed");
      setInspect(data);
      setPageStart(1);
      setPageEnd(Math.min(5, data.page_count));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Upload failed");
    } finally {
      setLoading(false);
    }
  };

  const selectedCount = inspect ? pageEnd - pageStart + 1 : 0;
  const rangeValid =
    inspect !== null &&
    pageStart >= 1 &&
    pageEnd >= pageStart &&
    pageEnd <= inspect.page_count &&
    selectedCount <= 5;

  const handleChunk = async () => {
    if (!inspect || !rangeValid || !ready) return;
    setError(null);
    setLoading(true);
    try {
      const res = await fetch("/documents/chunk", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          doc_id: inspect.doc_id,
          page_start: pageStart,
          page_end: pageEnd,
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Chunking failed");
      setResult(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Chunking failed");
    } finally {
      setLoading(false);
    }
  };

  const doclingFailedWarn = result?.warnings.find((w) => w.code === "docling_failed");

  return (
    <div className="bg-white border border-[#E5E7EB] rounded-xl p-6 sm:p-8 space-y-6">
      {!ready && (
        <div className="border border-amber-200 bg-amber-50 text-amber-900 rounded-xl p-4 text-sm">
          Warming up, the first run can take a minute
        </div>
      )}

      <div>
        <h2 className="text-xl font-semibold text-[#1F2937]">Docling Demo Ingestion</h2>
        <p className="text-sm text-gray-600 mt-1">
          Upload a document to inspect page count and chunk up to 5 contiguous pages.
        </p>
      </div>

      <input
        type="file"
        accept=".pdf,.docx,.md"
        onChange={(e) => {
          const f = e.target.files?.[0];
          if (f) void handleUpload(f);
        }}
        className="block w-full text-sm text-gray-700 file:mr-4 file:py-2 file:px-4 file:rounded-xl file:border file:border-[#E5E7EB] file:text-sm file:font-medium file:bg-[#F3F4F6] file:text-[#7A1F2B] hover:file:bg-[#E5E7EB]/60"
      />

      {error && (
        <div className="border border-red-300 bg-red-50 text-red-900 rounded-xl p-4 text-sm">
          {error}
        </div>
      )}

      {inspect && (
        <div className="border border-[#E5E7EB] rounded-xl p-5 space-y-4 bg-[#F3F4F6]/40">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <p className="text-sm font-semibold text-[#1F2937]">{inspect.filename}</p>
              <p className="text-xs text-gray-600">
                {inspect.page_count} page(s) · {(inspect.file_size / 1024).toFixed(1)} KB
              </p>
            </div>
            <span className="text-xs font-medium text-[#7A1F2B]">
              {selectedCount} of 5 pages selected
            </span>
          </div>

          <div className="text-xs text-gray-700 bg-white border border-[#E5E7EB] rounded-lg px-3 py-2">
            Demo preview: {Math.min(5, inspect.page_count)} of {inspect.page_count} pages. The
            downloaded bundle chunks the full document.
          </div>

          <div className="flex flex-wrap items-center gap-4">
            <label className="text-sm text-[#1F2937] flex items-center gap-2">
              Start page
              <input
                type="number"
                min={1}
                max={inspect.page_count}
                value={pageStart}
                onChange={(e) => setPageStart(Number(e.target.value))}
                className="w-20 px-2.5 py-1 border border-[#E5E7EB] rounded-lg bg-white"
              />
            </label>
            <label className="text-sm text-[#1F2937] flex items-center gap-2">
              End page
              <input
                type="number"
                min={1}
                max={inspect.page_count}
                value={pageEnd}
                onChange={(e) => setPageEnd(Number(e.target.value))}
                className="w-20 px-2.5 py-1 border border-[#E5E7EB] rounded-lg bg-white"
              />
            </label>
            <button
              type="button"
              disabled={!ready || !rangeValid || loading}
              onClick={() => void handleChunk()}
              className="px-5 py-2 rounded-xl text-sm font-medium text-white bg-[#7A1F2B] hover:bg-[#5E1722] disabled:opacity-40 disabled:cursor-not-allowed cursor-pointer"
            >
              {loading ? "Chunking…" : "Chunk"}
            </button>
          </div>
        </div>
      )}

      {doclingFailedWarn && (
        <div
          role="alert"
          className="border border-amber-300 bg-amber-50 text-amber-950 rounded-xl p-4 text-sm"
        >
          {doclingFailedWarn.message}
        </div>
      )}

      {result && (
        <div className="space-y-4">
          <div className="grid grid-cols-2 sm:grid-cols-3 gap-3 text-sm">
            <div className="border border-[#E5E7EB] rounded-xl p-3">
              <span className="text-xs text-gray-500">Chunks</span>
              <p className="font-semibold">{result.stats.chunk_count}</p>
            </div>
            <div className="border border-[#E5E7EB] rounded-xl p-3">
              <span className="text-xs text-gray-500">Token p50 / p95</span>
              <p className="font-semibold">
                {result.stats.token_p50} / {result.stats.token_p95}
              </p>
            </div>
            <div className="border border-[#E5E7EB] rounded-xl p-3">
              <span className="text-xs text-gray-500">With headings</span>
              <p className="font-semibold">{result.stats.pct_with_headings}%</p>
            </div>
          </div>

          <div className="space-y-3 max-h-[500px] overflow-y-auto">
            {result.chunks.map((ch) => (
              <div key={ch.id} className="border border-[#E5E7EB] rounded-xl p-4 space-y-2">
                <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                  <span className="font-semibold text-[#1F2937]">
                    {ch.headings.length > 0 ? ch.headings.join(" > ") : "No heading"}
                  </span>
                  <div className="flex items-center gap-2">
                    {ch.page_numbers.length > 0 && (
                      <span className="px-2 py-0.5 rounded bg-[#F3F4F6] border border-[#E5E7EB]">
                        pp. {ch.page_numbers.join(", ")}
                      </span>
                    )}
                    {ch.parser === "rules" && (
                      <span className="px-2 py-0.5 rounded bg-amber-100 text-amber-900 font-medium">
                        Fallback
                      </span>
                    )}
                  </div>
                </div>
                <p className="text-sm text-gray-700 whitespace-pre-wrap">{ch.display_text}</p>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
};
