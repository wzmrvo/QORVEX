import { useState } from "react";
import {
  deleteAccountData,
  submitFeedbackApi,
  updatePrivacySettings,
} from "../api";
import type {
  AuthUser,
  NoticeState,
  PrivacySettings,
  ReadinessInfo,
  UsageSummary,
} from "../types";

type SettingsViewProps = {
  user: AuthUser;
  privacy: PrivacySettings;
  usage: UsageSummary;
  readiness: ReadinessInfo | null;
  onRefresh: () => Promise<void>;
  onNotice: (n: NoticeState) => void;
};

export function SettingsView({
  user,
  privacy,
  usage,
  readiness,
  onRefresh,
  onNotice,
}: SettingsViewProps) {
  const [fbCategory, setFbCategory] = useState("general");
  const [fbMessage, setFbMessage] = useState("");
  const [confirmDeleteData, setConfirmDeleteData] = useState(false);

  async function togglePrivacy(patch: Partial<PrivacySettings>) {
    try {
      await updatePrivacySettings(patch);
      await onRefresh();
      onNotice({ tone: "success", text: "Privacy & spending preference saved." });
    } catch (err) {
      onNotice({ tone: "error", text: err instanceof Error ? err.message : "Failed to save." });
    }
  }

  async function handleSubmitFeedback(e: React.FormEvent) {
    e.preventDefault();
    if (!fbMessage.trim()) return;
    try {
      await submitFeedbackApi(fbCategory, fbMessage);
      setFbMessage("");
      onNotice({ tone: "success", text: "Beta feedback submitted. Thank you!" });
    } catch (err) {
      onNotice({ tone: "error", text: err instanceof Error ? err.message : "Failed to submit." });
    }
  }

  async function handleDeleteAllData() {
    try {
      await deleteAccountData();
      setConfirmDeleteData(false);
      await onRefresh();
      onNotice({ tone: "info", text: "All your operational conversations, memory, and documents were deleted." });
    } catch (err) {
      onNotice({ tone: "error", text: err instanceof Error ? err.message : "Deletion failed." });
    }
  }

  return (
    <section className="secondary-view" aria-labelledby="settings-heading">
      <header className="view-header">
        <div>
          <h2 id="settings-heading" className="view-title">
            Account, Spending Guard & Beta Trial
          </h2>
          <p className="view-subtitle">
            Signed in as <strong>{user.email}</strong> ({user.user_id.slice(0, 8)}).
          </p>
        </div>
      </header>

      <div className="panel-card">
        <h3 className="card-heading">Spending & Privacy Controls</h3>
        <div className="toggle-grid">
          <label className="checkbox-inline">
            <input
              type="checkbox"
              checked={privacy.allow_paid_requests}
              onChange={(e) => void togglePrivacy({ allow_paid_requests: e.target.checked })}
            />
            <span>Authorize paid API requests (default OFF — ₱0 protection)</span>
          </label>
          <label className="checkbox-inline">
            <input
              type="checkbox"
              checked={privacy.allow_unverified_free}
              onChange={(e) => void togglePrivacy({ allow_unverified_free: e.target.checked })}
            />
            <span>Allow unverified free-tier models</span>
          </label>
          <label className="checkbox-inline">
            <input
              type="checkbox"
              checked={privacy.send_vault_context}
              onChange={(e) => void togglePrivacy({ send_vault_context: e.target.checked })}
            />
            <span>Include relevant Obsidian vault notes in prompt context</span>
          </label>
        </div>
      </div>

      <div className="split-grid">
        <div className="panel-card">
          <h3 className="card-heading">Your Usage Summary</h3>
          <dl className="inspector-list">
            <div className="inspector-row">
              <dt>Total Requests</dt>
              <dd className="mono tabular">{usage.total_requests}</dd>
            </div>
            <div className="inspector-row">
              <dt>Input Tokens</dt>
              <dd className="mono tabular">{usage.total_input_tokens}</dd>
            </div>
            <div className="inspector-row">
              <dt>Output Tokens</dt>
              <dd className="mono tabular">{usage.total_output_tokens}</dd>
            </div>
          </dl>
        </div>

        <div className="panel-card">
          <h3 className="card-heading">System Readiness</h3>
          {readiness ? (
            <dl className="inspector-list">
              <div className="inspector-row">
                <dt>Auth Service</dt>
                <dd className="mono">{readiness.auth_configured ? "Configured" : "Unconfigured"}</dd>
              </div>
              {Object.entries(readiness.providers).map(([pid, info]) => (
                <div key={pid} className="inspector-row">
                  <dt>{pid}</dt>
                  <dd className="mono">
                    {info.configured ? "KEY_SET" : "UNCONFIGURED"}
                    {info.free_tier_available ? " · Free Tier" : ""}
                  </dd>
                </div>
              ))}
            </dl>
          ) : (
            <p className="muted-copy">Readiness unavailable.</p>
          )}
        </div>
      </div>

      <div className="panel-card">
        <h3 className="card-heading">Beta Trial Notice & Feedback</h3>
        <p className="muted-copy">
          QORVEX is in controlled beta. AI-generated answers and reviewers may contain inaccuracies;
          verify critical facts against source documents. Local AI (Ollama/llama.cpp), Offline Mode,
          and live Meta AI generation are deferred for a future phase.
        </p>
        <form className="inline-form" onSubmit={(e) => void handleSubmitFeedback(e)}>
          <select
            aria-label="Feedback category"
            className="dark-select"
            value={fbCategory}
            onChange={(e) => setFbCategory(e.target.value)}
          >
            <option value="general">General Feedback</option>
            <option value="bug">Bug Report</option>
            <option value="provider">AI Provider / Failover</option>
            <option value="documents">Document Intelligence</option>
          </select>
          <textarea
            rows={3}
            placeholder="Share trial feedback or report an issue…"
            value={fbMessage}
            onChange={(e) => setFbMessage(e.target.value)}
          />
          <button type="submit" className="send-btn">
            Submit Beta Feedback
          </button>
        </form>
      </div>

      <div className="panel-card">
        <h3 className="card-heading">Data Deletion</h3>
        <p className="muted-copy">
          Permanently delete your conversations, memories, projects, uploaded documents, and usage
          logs from QORVEX.
        </p>
        {!confirmDeleteData ? (
          <button
            type="button"
            className="inline-confirm-btn danger"
            onClick={() => setConfirmDeleteData(true)}
          >
            Delete All My QORVEX Data
          </button>
        ) : (
          <div className="delete-confirm-actions">
            <button
              type="button"
              className="inline-confirm-btn danger"
              onClick={() => void handleDeleteAllData()}
            >
              Confirm Permanent Deletion
            </button>
            <button
              type="button"
              className="inline-confirm-btn"
              onClick={() => setConfirmDeleteData(false)}
            >
              Cancel
            </button>
          </div>
        )}
      </div>
    </section>
  );
}
