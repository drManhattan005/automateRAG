import React from "react";
import type { DocType, PresetInfo } from "../types";

interface DocTypeStepProps {
  presets: PresetInfo[];
  selectedType: DocType | null;
  onSelect: (docType: DocType) => void;
  onBack: () => void;
  onNext: () => void;
}

export const DocTypeStep: React.FC<DocTypeStepProps> = ({
  presets,
  selectedType,
  onSelect,
  onBack,
  onNext,
}) => {
  return (
    <div className="bg-white border border-[#E5E7EB] rounded-xl p-6 sm:p-8 space-y-6">
      <div>
        <h2 className="text-xl font-semibold text-[#1F2937]">Select document type</h2>
        <p className="text-sm text-gray-600 mt-1">
          Choose the structure that best matches your document. Nothing is preselected or guessed.
        </p>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        {presets.map((preset) => {
          const isSelected = selectedType === preset.name;
          return (
            <button
              key={preset.name}
              type="button"
              onClick={() => onSelect(preset.name)}
              className={`text-left rounded-xl p-5 border transition-colors cursor-pointer flex flex-col justify-between ${
                isSelected
                  ? "border-[#7A1F2B] bg-[#7A1F2B]/[0.03] ring-1 ring-[#7A1F2B]"
                  : "border-[#E5E7EB] bg-white hover:border-[#7A1F2B]/50"
              }`}
            >
              <div>
                <div className="flex items-center justify-between gap-2 mb-2">
                  <h3 className="text-base font-semibold text-[#1F2937]">{preset.label}</h3>
                  <span
                    className={`w-4 h-4 rounded-full border flex items-center justify-center ${
                      isSelected ? "border-[#7A1F2B]" : "border-gray-300"
                    }`}
                  >
                    {isSelected && <span className="w-2 h-2 rounded-full bg-[#7A1F2B]" />}
                  </span>
                </div>
                <p className="text-sm text-gray-600 leading-relaxed mb-4">
                  {preset.description}
                </p>
              </div>
              <div>
                <p className="text-[11px] font-semibold uppercase tracking-wide text-gray-500 mb-1.5">
                  Extracted metadata
                </p>
                <div className="flex flex-wrap gap-1.5">
                  {preset.extractors.map((ext) => (
                    <span
                      key={ext}
                      className="text-xs px-2 py-0.5 rounded-md bg-[#F3F4F6] text-[#7A1F2B] border border-[#E5E7EB] font-mono"
                    >
                      {ext}
                    </span>
                  ))}
                </div>
              </div>
            </button>
          );
        })}
      </div>

      <div className="flex items-center justify-between pt-2">
        <button
          type="button"
          onClick={onBack}
          className="px-4 py-2.5 rounded-xl text-sm font-medium text-[#1F2937] border border-[#E5E7EB] hover:bg-[#F3F4F6] cursor-pointer"
        >
          Back
        </button>
        <button
          type="button"
          disabled={!selectedType}
          onClick={onNext}
          className="px-5 py-2.5 rounded-xl text-sm font-medium text-white bg-[#7A1F2B] hover:bg-[#5E1722] disabled:opacity-40 disabled:cursor-not-allowed cursor-pointer transition-colors"
        >
          Next
        </button>
      </div>
    </div>
  );
};
