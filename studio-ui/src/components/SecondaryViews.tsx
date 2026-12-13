import { API_URL } from "../api";
import type { ApiStatus, NavSection } from "../types";

type SecondaryViewsProps = {
  section: Exclude<NavSection, "chat">;
  providers: string[];
  apiStatus: ApiStatus;
  conversationCount: number;
  onReturnToChat: () => void;
};

const TARGET_PROVIDERS = [
  {
    id: "openai",
    name: "OpenAI",
    detail: "GPT model families via official OpenAI SDK",
  },
  {
    id: "anthropic",
    name: "Anthropic Claude",
    detail: "Claude model families via official Anthropic SDK",
  },
  {
    id: "gemini",
    name: "Google Gemini",
    detail: "Gemini model families via official Google GenAI SDK",
  },
];

const VAULT_DIRECTORIES = [
  { name: "00 - Core", purpose: "QORVEX identity and core architecture notes" },
  { name: "01 - Memory", purpose: "Approved persistent memory notes" },
  { name: "02 - Projects", purpose: "Per-project context and architecture boundaries" },
  { name: "03 - Knowledge", purpose: "Technical references and documentation" },
  { name: "04 - Agents", purpose: "Agent definitions and conventions" },
  { name: "05 - Skills", purpose: "Reusable development workflows" },
  { name: "06 - Integrations", purpose: "External provider & tool notes" },
  { name: "07 - Resources", purpose: "Supporting assets and attachments" },
];

export function SecondaryViews({
  section,
  providers,
  apiStatus,
  conversationCount,
  onReturnToChat,
}: SecondaryViewsProps) {
  if (section === "models") {
    return (
      <section className="secondary-view" aria-labelledby="models-heading">
        <header className="view-header">
          <div>
            <h2 id="models-heading" className="view-title">
              Model Ecosystem
            </h2>
            <p className="view-subtitle">
              QORVEX integrates exactly three intelligence providers with zero-cost
              protection and explicit access-state tracking.
            </p>
          </div>
          <button type="button" className="secondary-btn" onClick={onReturnToChat}>
            Back to Chat
          </button>
        </header>

        <div className="card-grid">
          {TARGET_PROVIDERS.map((target) => {
            const isRegistered = providers.includes(target.id);
            return (
              <div key={target.id} className="info-card">
                <div className="info-card-top">
                  <strong className="info-card-title">{target.name}</strong>
                  <span className={`state-pill ${isRegistered ? "ready" : "unconfigured"}`}>
                    {isRegistered ? "REGISTERED" : "UNCONFIGURED"}
                  </span>
                </div>
                <p className="info-card-desc">{target.detail}</p>
                <div className="info-card-meta">
                  {isRegistered
                    ? "Active in ProviderRegistry"
                    : "Scheduled for Checkpoint 2–4"}
                </div>
              </div>
            );
          })}
        </div>
      </section>
    );
  }

  if (section === "knowledge") {
    return (
      <section className="secondary-view" aria-labelledby="knowledge-heading">
        <header className="view-header">
          <div>
            <h2 id="knowledge-heading" className="view-title">
              Obsidian Knowledge Vault
            </h2>
            <p className="view-subtitle">
              One centralized Markdown knowledge layer shared across all providers.
              Vault indexing, backlinks, and candidate memory approval arrive in
              Checkpoint 6.
            </p>
          </div>
          <button type="button" className="secondary-btn" onClick={onReturnToChat}>
            Back to Chat
          </button>
        </header>

        <div className="list-surface">
          {VAULT_DIRECTORIES.map((folder) => (
            <div key={folder.name} className="list-row">
              <span className="mono-key">{folder.name}</span>
              <span className="list-row-desc">{folder.purpose}</span>
            </div>
          ))}
        </div>
      </section>
    );
  }

  return (
    <section className="secondary-view" aria-labelledby="workspace-heading">
      <header className="view-header">
        <div>
          <h2 id="workspace-heading" className="view-title">
            Local Workspace
          </h2>
          <p className="view-subtitle">
            Verified Checkpoint 1 baseline status. Project explorer, code editing,
            and controlled command execution arrive in Checkpoints 7–9.
          </p>
        </div>
        <button type="button" className="secondary-btn" onClick={onReturnToChat}>
          Back to Chat
        </button>
      </header>

      <div className="list-surface">
        <div className="list-row">
          <span className="mono-key">Backend API</span>
          <span className="list-row-desc">
            {API_URL} · {apiStatus}
          </span>
        </div>
        <div className="list-row">
          <span className="mono-key">Persistence</span>
          <span className="list-row-desc">
            Supabase PostgreSQL · <span className="tabular">{conversationCount}</span>{" "}
            saved conversations
          </span>
        </div>
        <div className="list-row">
          <span className="mono-key">Active Providers</span>
          <span className="list-row-desc">
            <span className="tabular">{providers.length}</span> registered (legacy
            DeepSeek / FreeLLMAPI retired)
          </span>
        </div>
        <div className="list-row">
          <span className="mono-key">Spend Protection</span>
          <span className="list-row-desc">
            Zero-cost enforcement active — no paid API calls without explicit approval
          </span>
        </div>
      </div>
    </section>
  );
}
