import React from "react";
import type { PresetInfo } from "../types";

interface SettingsStepProps {
  preset: PresetInfo;
  maxTokens: number;
  overlapEnabled: boolean;
  overlapTokens: string;
  loading: boolean;
  error: string | null;
  onChangeMaxTokens: (val: number) => void;
  onChangeOverlapEnabled: (enabled: boolean) => void;
  onChangeOverlapTokens: (val: string) => void;
  onBack: () => void;
  onSubmit: () => void;
}

export const SettingsStep: React.FC<SettingsStepProps> = ({
  preset,
  maxTokens,
  overlapEnabled,
  overlapTokens,
  loading,
  error,
  onChangeMaxTokens,
  onChangeOverlapEnabled,
  onChangeOverlapTokens,
  onBack,
  onSubmit,
}) => {
  const maxOverlapAllowed = Math.floor(maxTokens / 2);
  const maxTokensValid = Number.isInteger(maxTokens) && maxTokens >= 50 && maxTokens <= 2000;

  const parsedOverlap = overlapTokens.trim() === "" ? NaN : Number(overlapTokens);
  const overlapValid =
    !overlapEnabled ||
    (Number.isInteger(parsedOverlap) && parsedOverlap >= 1 && parsedOverlap <= maxOverlapAllowed);

  const formValid = maxTokensValid && overlapValid;

  const summaryOverlap = overlapEnabled
    ? `${Number.isInteger(parsedOverlap) ? parsedOverlap : "?"} tokens overlap`
    : "no overlap";

  return (
    <div className="bg-white border border-[#E5E7EB] rounded-xl p-6 sm:p-8 space-y-6">
      <div>
        <h2 className="text-xl font-semibold text-[#1F2937]">Chunk settings</h2>
        <p className="text-sm text-gray-600 mt-1">
          Configure chunk size and overlap explicitly. These exact values are sent to the chunker.
        </p>
      </div>

      {/* Tokens per chunk */}
      <div className="border border-[#E5E7EB] rounded-xl p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <label htmlFor="max-tokens-num" className="text-sm font-semibold text-[#1F2937]">
              Tokens per chunk
            </label>
            <p className="text-xs text-gray-500">Maximum size of each chunk</p>
          </div>
          <div className="flex items-center gap-2 text-xs text-gray-600">
            <span>Recommended: {preset.recommended_max_tokens}</span>
            <button
              type="button"
              onClick={() => onChangeMaxTokens(preset.recommended_max_tokens)}
              className="px-2.5 py-1 rounded-lg border border-[#E5E7EB] text-[#7A1F2B] hover:bg-[#F3F4F6] font-medium cursor-pointer"
            >
              Use recommended
            </button>
          </div>
        </div>

        <div className="flex items-center gap-4">
          <input
            type="range"
            min={100}
            max={800}
            step={10}
            value={Math.min(800, Math.max(100, maxTokens || 100))}
            onChange={(e) => onChangeMaxTokens(Number(e.target.value))}
            className="flex-1 accent-[#7A1F2B] cursor-pointer"
          />
          <input
            id="max-tokens-num"
            type="number"
            min={50}
            max={2000}
            value={maxTokens}
            onChange={(e) => onChangeMaxTokens(Number(e.target.value))}
            className="w-24 px-3 py-1.5 text-sm border border-[#E5E7EB] rounded-lg text-right focus:outline-none focus:border-[#7A1F2B]"
          />
        </div>
        {!maxTokensValid && (
          <p className="text-xs text-red-700">
            Tokens per chunk must be an integer between 50 and 2000.
          </p>
        )}
      </div>

      {/* Overlap toggle */}
      <div className="border border-[#E5E7EB] rounded-xl p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <p className="text-sm font-semibold text-[#1F2937]">Overlap between split chunks</p>
            {preset.note && <p className="text-xs text-gray-500 mt-0.5">{preset.note}</p>}
          </div>
          <div className="inline-flex rounded-lg border border-[#E5E7EB] overflow-hidden">
            <button
              type="button"
              onClick={() => onChangeOverlapEnabled(true)}
              className={`px-4 py-1.5 text-sm font-medium cursor-pointer transition-colors ${
                overlapEnabled
                  ? "bg-[#7A1F2B] text-white"
                  : "bg-white text-[#1F2937] hover:bg-[#F3F4F6]"
              }`}
            >
              Yes
            </button>
            <button
              type="button"
              onClick={() => onChangeOverlapEnabled(false)}
              className={`px-4 py-1.5 text-sm font-medium cursor-pointer transition-colors ${
                !overlapEnabled
                  ? "bg-[#7A1F2B] text-white"
                  : "bg-white text-[#1F2937] hover:bg-[#F3F4F6]"
              }`}
            >
              No
            </button>
          </div>
        </div>

        {overlapEnabled && (
          <div className="pt-2 border-t border-[#E5E7EB] space-y-2">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <label htmlFor="overlap-tokens" className="text-sm font-medium text-[#1F2937]">
                Overlap tokens
              </label>
              <input
                id="overlap-tokens"
                type="number"
                min={1}
                max={maxOverlapAllowed}
                value={overlapTokens}
                onChange={(e) => onChangeOverlapTokens(e.target.value)}
                className="w-28 px-3 py-1.5 text-sm border border-[#E5E7EB] rounded-lg text-right focus:outline-none focus:border-[#7A1F2B]"
              />
            </div>
            <p className="text-xs text-gray-500">
              Repeats trailing whole sentences from the previous chunk when a long section is split
              mid-text. Allowed range: 1 to {maxOverlapAllowed} tokens (50% of {maxTokens}).
            </p>
            {!overlapValid && (
              <p className="text-xs text-red-700">
                Overlap tokens must be an integer between 1 and {maxOverlapAllowed}.
              </p>
            )}
          </div>
        )}
      </div>

      {/* Live summary line */}
      <div className="bg-[#F3F4F6] border border-[#E5E7EB] rounded-xl px-4 py-3 text-sm text-[#1F2937]">
        <span className="font-medium">{preset.label}</span>
        {" · "}up to {maxTokens || 0} tokens per chunk
        {" · "}
        {summaryOverlap}
      </div>

      {error && (
        <div
          role="alert"
          className="border border-red-300 bg-red-50 text-red-900 rounded-xl p-4 text-sm"
        >
          {error}
        </div>
      )}

      <div className="flex items-center justify-between pt-2">
        <button
          type="button"
          onClick={onBack}
          disabled={loading}
          className="px-4 py-2.5 rounded-xl text-sm font-medium text-[#1F2937] border border-[#E5E7EB] hover:bg-[#F3F4F6] cursor-pointer"
        >
          Back
        </button>
        <button
          type="button"
          disabled={!formValid || loading}
          onClick={onSubmit}
          className="px-5 py-2.5 rounded-xl text-sm font-medium text-white bg-[#7A1F2B] hover:bg-[#5E1722] disabled:opacity-40 disabled:cursor-not-allowed cursor-pointer transition-colors"
        >
          {loading ? "Chunking…" : "Start chunking"}
        </button>
      </div>
    </div>
  );
};
