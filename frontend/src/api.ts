import type { ChunkRequest, ChunkResponse, PresetInfo, UploadResponse } from "./types";

const BASE = "/api";

async function parseError(res: Response): Promise<string> {
  try {
    const data = await res.json();
    if (typeof data.detail === "string") return data.detail;
    if (Array.isArray(data.detail)) {
      return data.detail
        .map((e: { loc?: string[]; msg?: string }) => {
          const field = e.loc ? e.loc.slice(1).join(".") : "field";
          return `${field}: ${e.msg}`;
        })
        .join("; ");
    }
    return data.message || `Request failed (${res.status})`;
  } catch {
    return `Request failed (${res.status})`;
  }
}

export async function fetchPresets(): Promise<PresetInfo[]> {
  const res = await fetch(`${BASE}/presets`);
  if (!res.ok) throw new Error(await parseError(res));
  return res.json();
}

export async function uploadDocument(file: File): Promise<UploadResponse> {
  const form = new FormData();
  form.append("file", file);
  const res = await fetch(`${BASE}/upload`, { method: "POST", body: form });
  if (!res.ok) throw new Error(await parseError(res));
  return res.json();
}

export async function runChunking(payload: ChunkRequest): Promise<ChunkResponse> {
  const res = await fetch(`${BASE}/chunk`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) throw new Error(await parseError(res));
  return res.json();
}

export function getDownloadUrl(sessionId: string, format: "json" | "jsonl"): string {
  return `${BASE}/download/${encodeURIComponent(sessionId)}?format=${format}`;
}
