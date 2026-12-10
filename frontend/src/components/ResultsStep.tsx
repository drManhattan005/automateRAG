import React, { useMemo, useState } from "react";
import { getDownloadUrl } from "../api";
import type { Chunk, ChunkResponse } from "../types";

interface ResultsStepProps {
  sessionId: string;
  result: ChunkResponse;
  onChangeSettings: () => void;
}

const ChunkCard: React.FC<{ chunk: Chunk }> = ({ chunk }) => {
  const [expanded, setExpanded] = useState(false);
  const extraEntries = Object.entries(chunk.extra || {});
  const isLong = chunk.text.length > 320;
  const preview = isLong && !expanded ? `${chunk.text.slice(0, 320)}…` : chunk.text;

  return (
    <div className="border border-[#E5E7EB] rounded-xl p-4 bg-white space-y-2.5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2 min-w-0">
          <span className="text-xs font-mono text-gray-400">#{chunk.chunk_index + 1}</span>
          <span className="text-sm font-semibold text-[#1F2937] truncate">
            {chunk.heading_path.join(" > ")}
          </span>
        </div>
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <span className="px-2 py-0.5 rounded-md bg-[#F3F4F6] text-[#1F2937] border border-[#E5E7EB]">
            {chunk.token_count} tokens
          </span>
          {chunk.page_start !== null && (
            <span className="px-2 py-0.5 rounded-md bg-[#F3F4F6] text-gray-600 border border-[#E5E7EB]">
              {chunk.page_end && chunk.page_end !== chunk.page_start
                ? `pp. ${chunk.page_start}–${chunk.page_end}`
                : `p. ${chunk.page_start}`}
            </span>
          )}
          {chunk.overlap_tokens_actual > 0 && (
            <span className="px-2 py-0.5 rounded-md bg-[#F3F4F6] text-[#7A1F2B] border border-[#E5E7EB]">
              +{chunk.overlap_tokens_actual} overlap
            </span>
          )}
          {chunk.oversize && (
            <span className="px-2 py-0.5 rounded-md bg-amber-100 text-amber-900 font-medium">
              oversize
            </span>
          )}
          {chunk.split_forced && (
            <span className="px-2 py-0.5 rounded-md bg-red-100 text-red-900 font-medium">
              forced split
            </span>
          )}
        </div>
      </div>

      <pre className="whitespace-pre-wrap font-sans text-sm text-gray-700 leading-relaxed bg-[#F3F4F6]/50 rounded-lg p-3 border border-[#E5E7EB]/70">
        {preview}
      </pre>

      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap gap-1.5">
          {extraEntries.map(([key, val]) => (
            <span
              key={key}
              className="text-xs px-2 py-0.5 rounded-md bg-[#7A1F2B]/10 text-[#7A1F2B] border border-[#7A1F2B]/20 font-mono"
            >
              {key}: {Array.isArray(val) ? val.join(", ") : String(val)}
            </span>
          ))}
        </div>
        {isLong && (
          <button
            type="button"
            onClick={() => setExpanded((e) => !e)}
            className="text-xs font-medium text-[#7A1F2B] hover:text-[#5E1722] cursor-pointer"
          >
            {expanded ? "Show less" : "Expand"}
          </button>
        )}
      </div>
    </div>
  );
};

export const ResultsStep: React.FC<ResultsStepProps> = ({
  sessionId,
  result,
  onChangeSettings,
}) => {
  const [headingFilter, setHeadingFilter] = useState("");
  const [metadataFilter, setMetadataFilter] = useState<string>("all");

  const { stats, chunks, diagnostics } = result;
  const availableMetaKeys = useMemo(() => Object.keys(stats.extractor_coverage), [stats]);

  const filteredChunks = useMemo(() => {
    return chunks.filter((c) => {
      if (headingFilter.trim()) {
        const needle = headingFilter.trim().toLowerCase();
        const hay = c.heading_path.join(" > ").toLowerCase();
        if (!hay.includes(needle)) return false;
      }
      if (metadataFilter !== "all") {
        if (!(metadataFilter in (c.extra || {}))) return false;
      }
      return true;
    });
  }, [chunks, headingFilter, metadataFilter]);

  return (
    <div className="space-y-6">
      {/* Header & actions */}
      <div className="bg-white border border-[#E5E7EB] rounded-xl p-6 flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-xl font-semibold text-[#1F2937]">Chunking results</h2>
          <p className="text-sm text-gray-600 mt-0.5">
            {stats.chunk_count} chunk(s) generated · {diagnostics.dropped_duplicates} duplicate(s)
            dropped · {diagnostics.merged_small_chunks} small chunk(s) merged
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2.5">
          <button
            type="button"
            onClick={onChangeSettings}
            className="px-4 py-2 rounded-xl text-sm font-medium text-[#1F2937] border border-[#E5E7EB] hover:bg-[#F3F4F6] cursor-pointer"
          >
            Change settings
          </button>
          <a
            href={getDownloadUrl(sessionId, "json")}
            download="chunks.json"
            className="px-4 py-2 rounded-xl text-sm font-medium text-white bg-[#7A1F2B] hover:bg-[#5E1722] transition-colors"
          >
            Download JSON
          </a>
          <a
            href={getDownloadUrl(sessionId, "jsonl")}
            download="chunks.jsonl"
            className="px-4 py-2 rounded-xl text-sm font-medium text-[#7A1F2B] border border-[#7A1F2B] hover:bg-[#7A1F2B]/5 transition-colors"
          >
            Download JSONL
          </a>
        </div>
      </div>

      {/* Stats row */}
      <div className="grid grid-cols-2 sm:grid-cols-5 gap-3">
        <div className="bg-white border border-[#E5E7EB] rounded-xl p-4">
          <p className="text-xs text-gray-500">Chunks</p>
          <p className="text-2xl font-semibold text-[#1F2937] mt-1">{stats.chunk_count}</p>
        </div>
        <div className="bg-white border border-[#E5E7EB] rounded-xl p-4">
          <p className="text-xs text-gray-500">Avg tokens</p>
          <p className="text-2xl font-semibold text-[#1F2937] mt-1">{stats.avg_tokens}</p>
        </div>
        <div className="bg-white border border-[#E5E7EB] rounded-xl p-4">
          <p className="text-xs text-gray-500">Min / Max</p>
          <p className="text-2xl font-semibold text-[#1F2937] mt-1">
            {stats.min_tokens} / {stats.max_tokens}
          </p>
        </div>
        <div className="bg-white border border-[#E5E7EB] rounded-xl p-4">
          <p className="text-xs text-gray-500">Oversize</p>
          <p className="text-2xl font-semibold text-[#1F2937] mt-1">{stats.oversize_count}</p>
        </div>
        <div className="bg-white border border-[#E5E7EB] rounded-xl p-4 col-span-2 sm:col-span-1">
          <p className="text-xs text-gray-500">With overlap</p>
          <p className="text-2xl font-semibold text-[#1F2937] mt-1">
            {stats.chunks_with_overlap}
          </p>
        </div>
      </div>

      {/* Extractor coverage bars */}
      {availableMetaKeys.length > 0 && (
        <div className="bg-white border border-[#E5E7EB] rounded-xl p-5 space-y-3">
          <h3 className="text-sm font-semibold text-[#1F2937]">Extractor coverage</h3>
          <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 gap-4">
            {availableMetaKeys.map((key) => {
              const pct = stats.extractor_coverage[key] ?? 0;
              return (
                <div key={key} className="space-y-1">
                  <div className="flex justify-between text-xs">
                    <span className="font-mono text-[#1F2937]">{key}</span>
                    <span className="text-gray-600">{pct}%</span>
                  </div>
                  <div className="h-2 rounded-full bg-[#F3F4F6] overflow-hidden border border-[#E5E7EB]">
                    <div
                      className="h-full bg-[#7A1F2B]"
                      style={{ width: `${Math.min(100, Math.max(0, pct))}%` }}
                    />
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* Filters */}
      <div className="bg-white border border-[#E5E7EB] rounded-xl p-4 flex flex-wrap items-center gap-3">
        <input
          type="text"
          placeholder="Filter by heading…"
          value={headingFilter}
          onChange={(e) => setHeadingFilter(e.target.value)}
          className="flex-1 min-w-[200px] px-3 py-1.5 text-sm border border-[#E5E7EB] rounded-lg focus:outline-none focus:border-[#7A1F2B]"
        />
        <select
          value={metadataFilter}
          onChange={(e) => setMetadataFilter(e.target.value)}
          className="px-3 py-1.5 text-sm border border-[#E5E7EB] rounded-lg bg-white focus:outline-none focus:border-[#7A1F2B]"
        >
          <option value="all">All metadata fields</option>
          {availableMetaKeys.map((k) => (
            <option key={k} value={k}>
              Has {k}
            </option>
          ))}
        </select>
        <span className="text-xs text-gray-500">
          Showing {filteredChunks.length} of {chunks.length}
        </span>
      </div>

      {/* Scrollable chunk list */}
      <div className="space-y-3 max-h-[680px] overflow-y-auto pr-1">
        {filteredChunks.map((chunk) => (
          <ChunkCard key={chunk.chunk_id} chunk={chunk} />
        ))}
        {filteredChunks.length === 0 && (
          <div className="bg-white border border-[#E5E7EB] rounded-xl p-8 text-center text-sm text-gray-500">
            No chunks match the current filter.
          </div>
        )}
      </div>
    </div>
  );
};
