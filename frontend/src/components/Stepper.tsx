import React from "react";

interface StepperProps {
  currentStep: 1 | 2 | 3 | 4;
}

const STEPS = [
  { id: 1, label: "Upload" },
  { id: 2, label: "Document type" },
  { id: 3, label: "Chunk settings" },
  { id: 4, label: "Results" },
] as const;

export const Stepper: React.FC<StepperProps> = ({ currentStep }) => {
  return (
    <nav aria-label="Progress" className="mb-8">
      <ol className="flex flex-wrap items-center gap-3 sm:gap-6">
        {STEPS.map((step, idx) => {
          const isActive = step.id === currentStep;
          const isDone = step.id < currentStep;
          return (
            <li key={step.id} className="flex items-center gap-2.5">
              <span
                className={`w-7 h-7 rounded-full text-xs font-semibold flex items-center justify-center border ${
                  isActive
                    ? "bg-[#7A1F2B] text-white border-[#7A1F2B]"
                    : isDone
                    ? "bg-[#7A1F2B]/10 text-[#7A1F2B] border-[#7A1F2B]"
                    : "bg-white text-gray-500 border-[#E5E7EB]"
                }`}
              >
                {step.id}
              </span>
              <span
                className={`text-sm font-medium ${
                  isActive ? "text-[#1F2937]" : isDone ? "text-[#7A1F2B]" : "text-gray-500"
                }`}
              >
                {step.label}
              </span>
              {idx < STEPS.length - 1 && (
                <span className="hidden sm:inline-block w-8 h-px bg-[#E5E7EB] ml-2" />
              )}
            </li>
          );
        })}
      </ol>
    </nav>
  );
};
