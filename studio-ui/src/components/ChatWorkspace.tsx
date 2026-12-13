import { useEffect, useRef } from "react";
import { AlertCircle, Send, Terminal, X } from "lucide-react";
import type { ChatMessage, NoticeState } from "../types";

type ChatWorkspaceProps = {
  messages: ChatMessage[];
  loading: boolean;
  message: string;
  onChangeMessage: (value: string) => void;
  onSend: () => void;
  provider: string;
  providers: string[];
  providersLoading: boolean;
  onChangeProvider: (value: string) => void;
  notice: NoticeState;
  onDismissNotice: () => void;
};

const STARTER_PROMPTS = [
  "Analyze this project's architecture",
  "Review backend error handling and boundaries",
  "Design the Checkpoint 2 provider catalog",
  "Summarize the Obsidian vault structure",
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
  providersLoading,
  onChangeProvider,
  notice,
  onDismissNotice,
}: ChatWorkspaceProps) {
  const endRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const prefersReducedMotion =
      typeof window !== "undefined" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches;

    endRef.current?.scrollIntoView({
      behavior: prefersReducedMotion ? "auto" : "smooth",
      block: "end",
    });
  }, [messages.length, loading]);

  const noProviders = !providersLoading && providers.length === 0;

  return (
    <div className="chat-workspace">
      <div className="chat-scroll-region">
        <div className="chat-container">
          {messages.length === 0 ? (
            <div className="empty-state">
              <div className="empty-badge" aria-hidden="true">
                <Terminal size={20} />
              </div>
              <h2 className="empty-title">Start a conversation</h2>
              <p className="empty-subtitle">
                QORVEX owns your canonical conversation history and memory across
                OpenAI, Anthropic Claude, and Google Gemini.
              </p>

              {noProviders && (
                <div className="inline-callout" role="status">
                  <AlertCircle size={15} aria-hidden="true" />
                  <span>
                    No active AI providers are registered yet. Official OpenAI,
                    Anthropic Claude, and Google Gemini adapters are scheduled for
                    Checkpoint 2.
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
                      {!isUser && (
                        <span className="provider-tag">
                          {item.provider || provider || "provider"}
                        </span>
                      )}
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
                  <div className="thinking-state">Thinking…</div>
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
            <div
              className={`notice-banner ${notice.tone}`}
              role="status"
              aria-live="polite"
            >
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
                    {providersLoading && <option value="">Loading providers…</option>}
                    {!providersLoading && providers.length === 0 && (
                      <option value="">No providers registered</option>
                    )}
                    {providers.map((item) => (
                      <option key={item} value={item}>
                        {formatProviderName(item)}
                      </option>
                    ))}
                  </select>
                </div>

                <span className="shortcut-hint">Enter to send · Shift+Enter newline</span>
              </div>

              <button
                type="button"
                className="send-btn"
                disabled={!message.trim() || loading || !provider}
                onClick={onSend}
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
