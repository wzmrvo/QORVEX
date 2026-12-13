import { Network, Sparkles } from "lucide-react";

type ProviderIconProps = {
  provider: string;
  modelId?: string;
  routedVia?: string;
  size?: number;
};

export function ProviderIcon({ provider, modelId, routedVia, size = 15 }: ProviderIconProps) {
  const key = (provider || "").trim().toLowerCase();
  const labelMap: Record<string, string> = {
    openai: "OpenAI",
    anthropic: "Anthropic Claude",
    gemini: "Google Gemini",
    freellmapi: "FreeLLMAPI Gateway",
    auto: "QORVEX Auto",
  };
  const label = labelMap[key] || "QORVEX AI";
  const detail = routedVia ? `${routedVia} (via gateway)` : modelId;
  const tooltip = detail ? `${label} · ${detail}` : label;

  if (key === "openai") {
    return (
      <span className="provider-icon-badge provider-openai" title={tooltip} aria-label={tooltip}>
        <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="M12 2.5a4.5 4.5 0 0 1 3.9 2.25 4.5 4.5 0 0 1 5.6 5.6 4.5 4.5 0 0 1-1.95 7.4 4.5 4.5 0 0 1-7.55 3.75 4.5 4.5 0 0 1-7.55-3.75 4.5 4.5 0 0 1-1.95-7.4 4.5 4.5 0 0 1 5.6-5.6A4.5 4.5 0 0 1 12 2.5Z" />
          <path d="M12 8.2v7.6M8.7 10.1l6.6 3.8M15.3 10.1l-6.6 3.8" />
        </svg>
      </span>
    );
  }

  if (key === "anthropic") {
    return (
      <span className="provider-icon-badge provider-anthropic" title={tooltip} aria-label={tooltip}>
        <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="M14.8 4.5 20 19.5" />
          <path d="M9.2 4.5 4 19.5" />
          <path d="M9.2 4.5h2.2l5.2 15" />
          <path d="M6.4 14.5h5.8" />
        </svg>
      </span>
    );
  }

  if (key === "gemini") {
    return (
      <span className="provider-icon-badge provider-gemini" title={tooltip} aria-label={tooltip}>
        <svg width={size} height={size} viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
          <path d="M12 2.5c.6 5.1 4.4 8.9 9.5 9.5-5.1.6-8.9 4.4-9.5 9.5-.6-5.1-4.4-8.9-9.5-9.5 5.1-.6 8.9-4.4 9.5-9.5Z" />
        </svg>
      </span>
    );
  }

  if (key === "freellmapi") {
    return (
      <span className="provider-icon-badge provider-freellmapi" title={tooltip} aria-label={tooltip}>
        <Network size={size} aria-hidden="true" />
      </span>
    );
  }

  return (
    <span className="provider-icon-badge" title={tooltip} aria-label={tooltip}>
      <Sparkles size={size} aria-hidden="true" />
    </span>
  );
}
