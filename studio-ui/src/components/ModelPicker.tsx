import { useEffect, useRef, useState } from "react";
import { ChevronDown, KeyRound, Sparkles } from "lucide-react";
import type { ModelEntry, PrivacySettings, ProviderId, SettingsTab } from "../types";
import { getModelDisplayStatus } from "../utils/modelStatus";

type ModelPickerProps = {
  provider: string;
  modelId: string;
  models: ModelEntry[];
  privacy: PrivacySettings;
  disabled?: boolean;
  loading?: boolean;
  onSelect: (provider: string, modelId: string) => void;
  onOpenSettings: (tab: SettingsTab) => void;
};

const PROVIDER_LABELS: Record<ProviderId, string> = {
  gemini: "Google Gemini",
  freellmapi: "FreeLLMAPI Gateway",
  openai: "OpenAI",
  anthropic: "Anthropic Claude",
};

const PROVIDER_ORDER: readonly ProviderId[] = ["gemini", "freellmapi", "openai", "anthropic"];

export function ModelPicker({
  provider,
  modelId,
  models,
  privacy,
  disabled,
  loading,
  onSelect,
  onOpenSettings,
}: ModelPickerProps) {
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    function handleOutside(event: MouseEvent) {
      if (rootRef.current && !rootRef.current.contains(event.target as Node)) {
        setOpen(false);
      }
    }
    function handleKey(event: KeyboardEvent) {
      if (event.key === "Escape") {
        setOpen(false);
      }
    }
    document.addEventListener("mousedown", handleOutside);
    window.addEventListener("keydown", handleKey);
    return () => {
      document.removeEventListener("mousedown", handleOutside);
      window.removeEventListener("keydown", handleKey);
    };
  }, [open]);

  const isAuto = provider === "auto" || modelId === "auto";
  const hasAnySendable = models.some((m) => getModelDisplayStatus(m, privacy).sendable);

  const activeModel =
    !isAuto
      ? models.find((m) => m.model_id === modelId) ||
        models.find((m) => m.provider === provider) ||
        models[0]
      : undefined;
  const activeStatus = activeModel
    ? getModelDisplayStatus(activeModel, privacy)
    : hasAnySendable
      ? { label: "Auto Ready", tone: "ready" as const, sendable: true }
      : { label: "Configure", tone: "warning" as const, sendable: false };

  return (
    <div className="model-picker" ref={rootRef}>
      <button
        type="button"
        className="model-picker-trigger"
        disabled={disabled || loading || models.length === 0}
        aria-haspopup="listbox"
        aria-expanded={open}
        onClick={() => setOpen((prev) => !prev)}
      >
        <span className={`picker-dot ${activeStatus.tone}`} aria-hidden="true" />
        <span className="model-picker-name">
          {loading
            ? "Loading models…"
            : isAuto
              ? "Automatic"
              : activeModel?.display_name || "Select Model"}
        </span>
        <span className="model-picker-provider">
          {isAuto
            ? "QORVEX Auto"
            : activeModel
              ? PROVIDER_LABELS[activeModel.provider] || activeModel.provider
              : ""}
        </span>
        <ChevronDown size={14} aria-hidden="true" />
      </button>

      {open && (
        <div className="model-picker-popover" role="listbox" aria-label="Select AI model">
          <div className="model-picker-scroll">
            <div className="picker-group">
              <div className="picker-group-label">Intelligent Routing</div>
              <button
                type="button"
                role="option"
                aria-selected={isAuto}
                className={`picker-option picker-auto-option ${isAuto ? "selected" : ""}`}
                onClick={() => {
                  onSelect("auto", "auto");
                  setOpen(false);
                }}
              >
                <div className="picker-option-main">
                  <span className="picker-option-title picker-auto-title">
                    <Sparkles size={13} aria-hidden="true" />
                    <span>Automatic (QORVEX Auto)</span>
                  </span>
                  <span className="picker-option-family">
                    Best free or authorized route across Gemini, FreeLLMAPI, OpenAI &amp; Claude
                  </span>
                </div>
                <span className={`picker-status-pill ${hasAnySendable ? "ready" : "warning"}`}>
                  {hasAnySendable ? "Auto Ready" : "Needs Setup"}
                </span>
              </button>
            </div>

            {PROVIDER_ORDER.map((pid) => {
              const rawGroup = models.filter((m) => m.provider === pid);
              if (rawGroup.length === 0) return null;
              const hasLiveVerified = rawGroup.some(
                (m) => m.dimensions?.auth_valid === true && m.dimensions?.model_exists === true
              );
              const visibleGroup = (
                hasLiveVerified
                  ? rawGroup.filter((m) => m.dimensions?.model_exists !== false)
                  : rawGroup
              ).slice();

              visibleGroup.sort((a, b) => {
                if (a.model_id === "freellmapi:auto") return -1;
                if (b.model_id === "freellmapi:auto") return 1;
                const aReady = getModelDisplayStatus(a, privacy).sendable ? 0 : 1;
                const bReady = getModelDisplayStatus(b, privacy).sendable ? 0 : 1;
                return aReady - bReady;
              });

              return (
                <div key={pid} className="picker-group">
                  <div className="picker-group-label">
                    {PROVIDER_LABELS[pid]}
                    {hasLiveVerified ? " (Live)" : ""}
                  </div>
                  {visibleGroup.map((m) => {
                    const status = getModelDisplayStatus(m, privacy);
                    const isSelected = !isAuto && m.model_id === activeModel?.model_id;
                    return (
                      <button
                        key={m.model_id}
                        type="button"
                        role="option"
                        aria-selected={isSelected}
                        className={`picker-option ${isSelected ? "selected" : ""}`}
                        onClick={() => {
                          onSelect(m.provider, m.model_id);
                          setOpen(false);
                        }}
                      >
                        <div className="picker-option-main">
                          <span className="picker-option-title">{m.display_name}</span>
                          <span className="picker-option-family">{m.family}</span>
                        </div>
                        <span className={`picker-status-pill ${status.tone}`}>{status.label}</span>
                      </button>
                    );
                  })}
                </div>
              );
            })}
          </div>
          <div className="model-picker-footer">
            <button
              type="button"
              className="picker-config-link"
              onClick={() => {
                setOpen(false);
                onOpenSettings("keys");
              }}
            >
              <KeyRound size={13} aria-hidden="true" />
              <span>Configure API keys &amp; FreeLLMAPI</span>
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
