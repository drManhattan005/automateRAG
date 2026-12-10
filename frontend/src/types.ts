export type DocType = "catalogue" | "policy" | "api_docs";
export type SourceFormat = "pdf" | "docx" | "markdown";

export interface OutlineItem {
  level: number;
  text: string;
  page: number | null;
  confidence: number;
}

export interface ParseWarning {
  code: string;
  message: string;
  count?: number | null;
  page?: number | null;
}

export interface UploadResponse {
  session_id: string;
  filename: string;
  format: SourceFormat;
  pages: number | null;
  outline: OutlineItem[];
  warnings: ParseWarning[];
}

export interface PresetInfo {
  name: DocType;
  label: string;
  description: string;
  unit: string;
  recommended_max_tokens: number;
  recommended_overlap_tokens: number;
  min_tokens: number;
  table_mode: string;
  keep_code_whole: boolean;
  extractors: string[];
  note?: string | null;
}

export interface ChunkRequest {
  session_id: string;
  doc_type: DocType;
  max_tokens: number;
  overlap_enabled: boolean;
  overlap_tokens?: number | null;
}

export interface Chunk {
  text: string;
  text_for_embedding: string;
  token_count: number;
  oversize: boolean;
  split_forced: boolean;
  merged_sections: boolean;
  table?: string[][] | null;
  doc_id: string;
  chunk_id: string;
  doc_type: DocType;
  source_filename: string;
  source_format: SourceFormat;
  heading_path: string[];
  heading_level: number;
  page_start: number | null;
  page_end: number | null;
  block_types: string[];
  char_count: number;
  overlap_tokens_actual: number;
  chunk_index: number;
  prev_chunk_id: string | null;
  next_chunk_id: string | null;
  doc_title: string | null;
  parse_warnings: string[];
  max_tokens: number;
  overlap_enabled: boolean;
  overlap_tokens: number;
  extra: Record<string, unknown>;
}

export interface ChunkStats {
  chunk_count: number;
  avg_tokens: number;
  min_tokens: number;
  max_tokens: number;
  p95_tokens: number;
  oversize_count: number;
  split_forced_count: number;
  chunks_with_overlap: number;
  extractor_coverage: Record<string, number>;
}

export interface ChunkDiagnostics {
  dropped_duplicates: number;
  merged_small_chunks: number;
  forced_splits: number;
  oversize_blocks: number;
  overlap_skipped_boundaries: number;
  heading_path_tokens_max: number;
}

export interface ChunkResponse {
  stats: ChunkStats;
  chunks: Chunk[];
  diagnostics: ChunkDiagnostics;
  settings_used: ChunkRequest;
}
