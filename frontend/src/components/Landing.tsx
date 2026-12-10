import React from "react";

export type PipelineRoute = "manual" | "docling";

interface LandingProps {
  onSelectRoute: (route: PipelineRoute) => void;
}

export const Landing: React.FC<LandingProps> = ({ onSelectRoute }) => {
  return (
    <div className="min-h-screen flex items-center justify-center px-4">
      <div className="max-w-2xl w-full bg-white border border-[#E5E7EB] rounded-xl p-8 sm:p-10 text-center space-y-6">
        <div>
          <div className="inline-block px-3 py-1 rounded-full text-xs font-medium bg-[#F3F4F6] text-[#7A1F2B] border border-[#E5E7EB] mb-4">
            Doc-to-RAG Studio
          </div>
          <h1 className="text-3xl font-semibold tracking-tight text-[#1F2937] mb-2">
            Choose your parsing &amp; chunking route
          </h1>
          <p className="text-sm text-gray-600">
            Select how you want to parse and chunk your document before uploading.
          </p>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 text-left">
          <button
            type="button"
            onClick={() => onSelectRoute("manual")}
            className="border border-[#E5E7EB] hover:border-[#7A1F2B] rounded-xl p-5 bg-white hover:bg-[#7A1F2B]/[0.02] transition-colors cursor-pointer flex flex-col justify-between"
          >
            <div>
              <h2 className="text-base font-semibold text-[#1F2937] mb-1.5">
                Manual Heuristics
              </h2>
              <p className="text-sm text-gray-600 leading-relaxed">
                Explicitly configure document type, max tokens, overlap, and metadata extractors.
              </p>
            </div>
            <span className="mt-4 inline-block text-xs font-medium text-[#7A1F2B]">
              Start Manual Route →
            </span>
          </button>

          <button
            type="button"
            onClick={() => onSelectRoute("docling")}
            className="border border-[#E5E7EB] hover:border-[#7A1F2B] rounded-xl p-5 bg-white hover:bg-[#7A1F2B]/[0.02] transition-colors cursor-pointer flex flex-col justify-between"
          >
            <div>
              <h2 className="text-base font-semibold text-[#1F2937] mb-1.5">
                Docling
              </h2>
              <p className="text-sm text-gray-600 leading-relaxed">
                Layout-aware Docling parsing &amp; HybridChunker with 5-page demo preview and automatic fallback.
              </p>
            </div>
            <span className="mt-4 inline-block text-xs font-medium text-[#7A1F2B]">
              Start Docling Route →
            </span>
          </button>
        </div>

        <p className="text-xs text-gray-500">
          v1 handles digital PDF, Markdown and DOCX; scans are rejected.
        </p>
      </div>
    </div>
  );
};
