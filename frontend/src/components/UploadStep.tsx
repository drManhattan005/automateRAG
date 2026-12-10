import React, { useRef, useState } from "react";
import { uploadDocument } from "../api";
import type { UploadResponse } from "../types";
import { OutlineTree } from "./OutlineTree";

interface UploadStepProps {
  uploadResult: UploadResponse | null;
  fileSizeBytes: number | null;
  onUploaded: (result: UploadResponse, sizeBytes: number) => void;
  onNext: () => void;
}

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export const UploadStep: React.FC<UploadStepProps> = ({
  uploadResult,
  fileSizeBytes,
  onUploaded,
  onNext,
}) => {
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [dragging, setDragging] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleFile = async (file: File) => {
    setError(null);
    setLoading(true);
    try {
      const res = await uploadDocument(file);
      onUploaded(res, file.size);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Upload failed");
    } finally {
      setLoading(false);
    }
  };

  const onDrop = (e: React.DragEvent) => {
    e.preventDefault();
    setDragging(false);
    const file = e.dataTransfer.files?.[0];
    if (file) void handleFile(file);
  };

  return (
    <div className="bg-white border border-[#E5E7EB] rounded-xl p-6 sm:p-8 space-y-6">
      <div>
        <h2 className="text-xl font-semibold text-[#1F2937]">Upload a document</h2>
        <p className="text-sm text-gray-600 mt-1">
          Supported formats: digital PDF, Markdown (.md), and Word (.docx).
        </p>
      </div>

      <div
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={onDrop}
        onClick={() => inputRef.current?.click()}
        className={`border-2 border-dashed rounded-xl p-8 text-center cursor-pointer transition-colors ${
          dragging
            ? "border-[#7A1F2B] bg-[#7A1F2B]/5"
            : "border-[#E5E7EB] hover:border-[#7A1F2B]/60"
        }`}
      >
        <input
          ref={inputRef}
          type="file"
          accept=".pdf,.md,.markdown,.docx"
          className="hidden"
          onChange={(e) => {
            const file = e.target.files?.[0];
            if (file) void handleFile(file);
          }}
        />
        {loading ? (
          <p className="text-sm font-medium text-[#7A1F2B]">Parsing document…</p>
        ) : (
          <div className="space-y-1">
            <p className="text-sm font-medium text-[#1F2937]">
              Drag and drop your file here, or click to browse
            </p>
            <p className="text-xs text-gray-500">Max 10 MB · Up to 50 pages</p>
          </div>
        )}
      </div>

      {error && (
        <div
          role="alert"
          className="border border-red-300 bg-red-50 text-red-900 rounded-xl p-4 text-sm"
        >
          <span className="font-semibold">Upload rejected: </span>
          {error}
        </div>
      )}

      {uploadResult && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3 border border-[#E5E7EB] rounded-xl p-4 bg-[#F3F4F6]/50">
            <div>
              <p className="text-sm font-semibold text-[#1F2937]">{uploadResult.filename}</p>
              <p className="text-xs text-gray-600 mt-0.5">
                Format: <span className="uppercase font-medium">{uploadResult.format}</span>
                {fileSizeBytes !== null && ` · ${formatBytes(fileSizeBytes)}`}
                {uploadResult.pages !== null && ` · ${uploadResult.pages} page(s)`}
              </p>
            </div>
            <span className="text-xs font-medium px-2.5 py-1 rounded-full bg-emerald-50 text-emerald-800 border border-emerald-200">
              Parsed
            </span>
          </div>

          {uploadResult.warnings.length > 0 && (
            <div className="border border-amber-200 bg-amber-50 rounded-xl p-4 space-y-1">
              <p className="text-xs font-semibold text-amber-900 uppercase tracking-wide">
                Parser Diagnostics
              </p>
              <ul className="text-sm text-amber-900 list-disc list-inside space-y-0.5">
                {uploadResult.warnings.map((w, i) => (
                  <li key={`${w.code}-${i}`}>
                    <span className="font-mono text-xs">{w.code}</span>: {w.message}
                  </li>
                ))}
              </ul>
            </div>
          )}

          <OutlineTree outline={uploadResult.outline} />
        </div>
      )}

      <div className="flex justify-end pt-2">
        <button
          type="button"
          disabled={!uploadResult || loading}
          onClick={onNext}
          className="px-5 py-2.5 rounded-xl text-sm font-medium text-white bg-[#7A1F2B] hover:bg-[#5E1722] disabled:opacity-40 disabled:cursor-not-allowed cursor-pointer transition-colors"
        >
          Next
        </button>
      </div>
    </div>
  );
};
