import { useEffect, useRef, useState } from "react";
import { AlertCircle, Check, Copy, RotateCcw, Send, Terminal, X } from "lucide-react";
import type { ChatMessage, ModelEntry, NoticeState } from "../types";

type ChatWorkspaceProps = {
  messages: ChatMessage[];
  loading: boolean;
  message: string;
  onChangeMessage: (value: string) => void;
  onSend: (overrideText?: string) => void;
  provider: string;
  providers: string[];
  modelId: string;
  models: ModelEntry[];
  providersLoading: boolean;
  onChangeProvider: (value: string) => void;
  onChangeModel: (value: string) => void;
  failoverBanner: string | null;
  onDismissFailoverBanner: () => void;
  notice: NoticeState;
  onDismissNotice: () => void;
};

const STARTER_PROMPTS = [
  "Analyze this project's architecture",
  "Summarize our approved shared memories",
  "Explain how QORVEX failover handles quotas",
  "Draft study questions from uploaded notes",
];

function formatProviderName(name: string): string {
  if (name === "openai") return "OpenAI";
  if (name === "anthropic") return "Anthropic Claude";
  if (name === "gemini") return "Google Gemini";
  return name.charAt(0).toUpperCase() + name.slice(1);
}

export function ChatWorkspace({
  messages,
  loading,
  message,
  onChangeMessage,
  onSend,
  provider,
  providers,
  modelId,
  models,
  providersLoading,
  onChangeProvider,
  onChangeModel,
  failoverBanner,
  onDismissFailoverBanner,
  notice,
  onDismissNotice,
}: ChatWorkspaceProps) {
  const endRef = useRef<HTMLDivElement>(null);
  const [copiedId, setCopiedId] = useState<string | null>(null);

  useEffect(() => {
    const prefersReducedMotion =
      typeof window !== "undefined" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches;

    endRef.current?.scrollIntoView({
      behavior: prefersReducedMotion ? "auto" : "smooth",
      block: "end",
    });
  }, [messages.length, loading]);

  const providerModels = models.filter((m) => m.provider === provider);
  const families = Array.from(new Set(providerModels.map((m) => m.family)));
  const selectedModel = providerModels.find((m) => m.model_id === modelId) || providerModels[0];
  const selectedFamily = selectedModel?.family || families[0] || "";
  const familyModels = providerModels.filter((m) => m.family === selectedFamily);

  async function handleCopy(id: string, text: string) {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedId(id);
      window.setTimeout(() => setCopiedId((prev) => (prev === id ? null : prev)), 1500);
    } catch {
      // Ignore clipboard failures.
    }
  }

  function handleRetryLastUser() {
    if (loading) return;
    for (let i = messages.length - 1; i >= 0; i -= 1) {
      if (messages[i].role === "user") {
        onSend(messages[i].content);
        break;
      }
    }
  }

  const noProviders = !providersLoading && providers.length === 0;

  return (
    <div className="chat-workspace">
      <div className="chat-scroll-region">
        <div className="chat-container">
          {failoverBanner && (
            <div className="notice-banner info failover-banner" role="status" aria-live="polite">
              <span>{failoverBanner}</span>
              <button
                type="button"
                className="notice-dismiss"
                aria-label="Dismiss failover notification"
                onClick={onDismissFailoverBanner}
              >
                <X size={14} aria-hidden="true" />
              </button>
            </div>
          )}

          {messages.length === 0 ? (
            <div className="empty-state">
              <div className="empty-badge" aria-hidden="true">
                <Terminal size={20} />
              </div>
              <h2 className="empty-title">Start a conversation</h2>
              <p className="empty-subtitle">
                Switch freely between OpenAI, Anthropic Claude, and Google Gemini while
                QORVEX preserves canonical conversation history and approved shared memory.
              </p>

              {noProviders && (
                <div className="inline-callout" role="status">
                  <AlertCircle size={15} aria-hidden="true" />
                  <span>No active providers returned by backend.</span>
                </div>
              )}

              {selectedModel && selectedModel.access_status !== "FREE_AVAILABLE" && selectedModel.access_status !== "PAID_CONFIGURED" && (
                <div className="inline-callout" role="status">
                  <AlertCircle size={15} aria-hidden="true" />
                  <span>
                    Selected model <strong>{selectedModel.display_name}</strong> is{" "}
                    <span className="mono">{selectedModel.access_status}</span> —{" "}
                    {selectedModel.status_reason} Zero-cost guard blocks unauthorized paid requests.
                  </span>
                </div>
              )}

              <div className="starter-grid">
                {STARTER_PROMPTS.map((prompt) => (
                  <button
                    key={prompt}
                    type="button"
                    className="starter-card"
                    onClick={() => onChangeMessage(prompt)}
                  >
                    <span>{prompt}</span>
                  </button>
                ))}
              </div>
            </div>
          ) : (
            <div className="message-stream" aria-label="Conversation messages">
              {messages.map((item) => {
                const isUser = item.role === "user";
                return (
                  <article
                    key={item.id}
                    className={`message-entry ${isUser ? "user" : "assistant"}`}
                  >
                    <header className="message-header">
                      <span className="message-author">
                        {isUser
                          ? "You"
                          : formatProviderName(item.provider || provider || "assistant")}
                      </span>
                      {!isUser && item.model_id && (
                        <span className="provider-tag">{item.model_id}</span>
                      )}
                      {!isUser && item.cost_classification && (
                        <span className="cost-tag">{item.cost_classification}</span>
                      )}
                      <div className="message-actions">
                        <button
                          type="button"
                          className="row-action-btn"
                          aria-label="Copy message"
                          onClick={() => void handleCopy(item.id, item.content)}
                        >
                          {copiedId === item.id ? (
                            <Check size={13} aria-hidden="true" />
                          ) : (
                            <Copy size={13} aria-hidden="true" />
                          )}
                        </button>
                        {isUser && (
                          <button
                            type="button"
                            className="row-action-btn"
                            aria-label="Retry prompt"
                            disabled={loading}
                            onClick={handleRetryLastUser}
                          >
                            <RotateCcw size={13} aria-hidden="true" />
                          </button>
                        )}
                      </div>
                    </header>
                    <div className="message-body">{item.content}</div>
                  </article>
                );
              })}

              {loading && (
                <article className="message-entry assistant" aria-live="polite">
                  <header className="message-header">
                    <span className="message-author">
                      {formatProviderName(provider || "assistant")}
                    </span>
                  </header>
                  <div className="thinking-state">Generating response…</div>
                </article>
              )}
            </div>
          )}

          <div ref={endRef} />
        </div>
      </div>

      <div className="composer-dock">
        <div className="composer-inner">
          {notice && (
            <div className={`notice-banner ${notice.tone}`} role="status" aria-live="polite">
              <span>{notice.text}</span>
              <button
                type="button"
                className="notice-dismiss"
                aria-label="Dismiss notice"
                onClick={onDismissNotice}
              >
                <X size={14} aria-hidden="true" />
              </button>
            </div>
          )}

          <div className="composer-box">
            <label htmlFor="chat-composer" className="sr-only">
              Message
            </label>
            <textarea
              id="chat-composer"
              name="message"
              autoComplete="off"
              rows={2}
              placeholder="Describe a task or ask a question…"
              value={message}
              disabled={loading}
              onChange={(e) => onChangeMessage(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  onSend();
                }
              }}
            />

            <div className="composer-bar">
              <div className="composer-controls">
                <div className="select-wrap">
                  <label htmlFor="provider-select" className="sr-only">
                    AI Provider
                  </label>
                  <select
                    id="provider-select"
                    value={provider}
                    disabled={loading || providersLoading || providers.length === 0}
                    onChange={(e) => onChangeProvider(e.target.value)}
                  >
                    {providersLoading && <option value="">Loading…</option>}
                    {!providersLoading && providers.length === 0 && (
                      <option value="">No providers</option>
                    )}
                    {providers.map((item) => (
                      <option key={item} value={item}>
                        {formatProviderName(item)}
                      </option>
                    ))}
                  </select>
                </div>

                {families.length > 0 && (
                  <div className="select-wrap">
                    <label htmlFor="family-select" className="sr-only">
                      Model Family
                    </label>
                    <select
                      id="family-select"
                      value={selectedFamily}
                      disabled={loading}
                      onChange={(e) => {
                        const next = providerModels.find((m) => m.family === e.target.value);
                        if (next) onChangeModel(next.model_id);
                      }}
                    >
                      {families.map((fam) => (
                        <option key={fam} value={fam}>
                          {fam}
                        </option>
                      ))}
                    </select>
                  </div>
                )}

                {familyModels.length > 0 && (
                  <div className="select-wrap">
                    <label htmlFor="model-select" className="sr-only">
                      Model
                    </label>
                    <select
                      id="model-select"
                      value={selectedModel?.model_id || ""}
                      disabled={loading}
                      onChange={(e) => onChangeModel(e.target.value)}
                    >
                      {familyModels.map((m) => (
                        <option key={m.model_id} value={m.model_id}>
                          {m.display_name} ({m.access_status})
                        </option>
                      ))}
                    </select>
                  </div>
                )}
              </div>

              <button
                type="button"
                className="send-btn"
                disabled={!message.trim() || loading || !provider}
                onClick={() => onSend()}
              >
                <Send size={14} aria-hidden="true" />
                <span>{loading ? "Sending…" : "Send"}</span>
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
