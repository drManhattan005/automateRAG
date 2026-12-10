import { useEffect, useState } from "react";
import { fetchPresets, runChunking } from "./api";
import { DocTypeStep } from "./components/DocTypeStep";
import { DoclingDemo } from "./components/DoclingDemo";
import { Landing, type PipelineRoute } from "./components/Landing";
import { ResultsStep } from "./components/ResultsStep";
import { SettingsStep } from "./components/SettingsStep";
import { Stepper } from "./components/Stepper";
import { UploadStep } from "./components/UploadStep";
import type { ChunkResponse, DocType, PresetInfo, UploadResponse } from "./types";

export function App() {
  const [route, setRoute] = useState<PipelineRoute | null>(null);
  const [step, setStep] = useState<1 | 2 | 3 | 4>(1);
  const [presets, setPresets] = useState<PresetInfo[]>([]);
  const [presetsError, setPresetsError] = useState<string | null>(null);

  const [uploadResult, setUploadResult] = useState<UploadResponse | null>(null);
  const [fileSizeBytes, setFileSizeBytes] = useState<number | null>(null);

  // Step 2: nothing preselected
  const [docType, setDocType] = useState<DocType | null>(null);

  // Step 3: explicit settings
  const [maxTokens, setMaxTokens] = useState<number>(400);
  const [overlapEnabled, setOverlapEnabled] = useState<boolean>(false);
  const [overlapTokens, setOverlapTokens] = useState<string>("0");
  const [chunkLoading, setChunkLoading] = useState(false);
  const [chunkError, setChunkError] = useState<string | null>(null);

  // Step 4: results
  const [chunkResult, setChunkResult] = useState<ChunkResponse | null>(null);

  useEffect(() => {
    fetchPresets()
      .then(setPresets)
      .catch((err) =>
        setPresetsError(err instanceof Error ? err.message : "Failed to load presets")
      );
  }, []);

  const selectedPreset = presets.find((p) => p.name === docType) ?? null;

  const handleSelectDocType = (dt: DocType) => {
    setDocType(dt);
    const p = presets.find((x) => x.name === dt);
    if (p) {
      // Visibly prefill editable inputs with preset's recommended values
      setMaxTokens(p.recommended_max_tokens);
      const recOv = p.recommended_overlap_tokens;
      setOverlapEnabled(recOv > 0);
      setOverlapTokens(recOv > 0 ? String(recOv) : "20");
    }
  };

  const handleStartChunking = async () => {
    if (!uploadResult || !docType) return;
    setChunkError(null);
    setChunkLoading(true);
    try {
      const res = await runChunking({
        session_id: uploadResult.session_id,
        doc_type: docType,
        max_tokens: maxTokens,
        overlap_enabled: overlapEnabled,
        overlap_tokens: overlapEnabled ? Number(overlapTokens) : 0,
      });
      setChunkResult(res);
      setStep(4);
    } catch (err) {
      setChunkError(err instanceof Error ? err.message : "Chunking failed");
    } finally {
      setChunkLoading(false);
    }
  };

  if (!route) {
    return <Landing onSelectRoute={(r) => setRoute(r)} />;
  }

  return (
    <div className="min-h-screen bg-[#F3F4F6] text-[#1F2937]">
      <header className="bg-white border-b border-[#E5E7EB]">
        <div className="max-w-5xl mx-auto px-4 sm:px-6 py-4 flex items-center justify-between">
          <div className="flex items-center gap-3">
            <span className="w-3 h-3 rounded-full bg-[#7A1F2B]" />
            <span className="font-semibold text-[#1F2937]">Doc-to-RAG Studio</span>
            <span className="text-xs px-2 py-0.5 rounded-full bg-[#F3F4F6] text-[#7A1F2B] border border-[#E5E7EB]">
              {route === "manual" ? "Manual Heuristics" : "Docling"}
            </span>
          </div>
          <button
            type="button"
            onClick={() => setRoute(null)}
            className="text-xs font-medium text-[#7A1F2B] hover:text-[#5E1722] cursor-pointer"
          >
            Switch route
          </button>
        </div>
      </header>

      <main className="max-w-5xl mx-auto px-4 sm:px-6 py-8">
        {route === "docling" ? (
          <DoclingDemo />
        ) : (
          <>
            <Stepper currentStep={step} />

        {presetsError && (
          <div className="mb-6 border border-red-300 bg-red-50 text-red-900 rounded-xl p-4 text-sm">
            Could not load presets from backend: {presetsError}
          </div>
        )}

        {step === 1 && (
          <UploadStep
            uploadResult={uploadResult}
            fileSizeBytes={fileSizeBytes}
            onUploaded={(res, size) => {
              setUploadResult(res);
              setFileSizeBytes(size);
              setChunkResult(null);
            }}
            onNext={() => setStep(2)}
          />
        )}

        {step === 2 && (
          <DocTypeStep
            presets={presets}
            selectedType={docType}
            onSelect={handleSelectDocType}
            onBack={() => setStep(1)}
            onNext={() => setStep(3)}
          />
        )}

        {step === 3 && selectedPreset && (
          <SettingsStep
            preset={selectedPreset}
            maxTokens={maxTokens}
            overlapEnabled={overlapEnabled}
            overlapTokens={overlapTokens}
            loading={chunkLoading}
            error={chunkError}
            onChangeMaxTokens={setMaxTokens}
            onChangeOverlapEnabled={(enabled) => {
              setOverlapEnabled(enabled);
              if (enabled && (Number(overlapTokens) < 1 || Number.isNaN(Number(overlapTokens)))) {
                setOverlapTokens(
                  String(
                    selectedPreset.recommended_overlap_tokens > 0
                      ? selectedPreset.recommended_overlap_tokens
                      : Math.min(20, Math.floor(maxTokens / 2))
                  )
                );
              }
            }}
            onChangeOverlapTokens={setOverlapTokens}
            onBack={() => setStep(2)}
            onSubmit={() => void handleStartChunking()}
          />
        )}

        {step === 4 && uploadResult && chunkResult && (
          <ResultsStep
            sessionId={uploadResult.session_id}
            result={chunkResult}
            onChangeSettings={() => setStep(3)}
          />
        )}
          </>
        )}
      </main>
    </div>
  );
}

export default App;
