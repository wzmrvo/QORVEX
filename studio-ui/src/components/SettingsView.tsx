import { useEffect, useState } from "react";
import { ExternalLink, Eye, EyeOff, KeyRound, Network, RefreshCw, Trash2 } from "lucide-react";
import {
  deleteAccountData,
  discoverFreeLLMAPIModelsApi,
  fetchFreeLLMAPIConfigApi,
  fetchGeminiVerificationApi,
  fetchProviderKeysApi,
  removeProviderKeyApi,
  saveFreeLLMAPIConfigApi,
  saveProviderKeyApi,
  submitFeedbackApi,
  updateFailoverSettings,
  updatePrivacySettings,
  verifyFreeLLMAPIProviderApi,
  verifyGeminiProviderApi,
  verifyProviderApi,
} from "../api";
import type {
  AuthUser,
  FailoverEvent,
  FailoverSettings,
  FreeLLMAPIConfig,
  GeminiVerificationSnapshot,
  ModelEntry,
  NoticeState,
  PrivacySettings,
  ProviderDef,
  ProviderId,
  ProviderKeyStatus,
  ProviderVerificationResult,
  ProviderVerificationState,
  ReadinessInfo,
  SettingsTab,
  UsageSummary,
} from "../types";
import { getModelDisplayStatus } from "../utils/modelStatus";

type SettingsViewProps = {
  user: AuthUser;
  activeTab: SettingsTab;
  onChangeTab: (tab: SettingsTab) => void;
  privacy: PrivacySettings;
  usage: UsageSummary;
  readiness: ReadinessInfo | null;
  providers: ProviderDef[];
  models: ModelEntry[];
  failover: FailoverSettings;
  events: FailoverEvent[];
  onUseModelInChat: (provider: string, modelId: string) => void;
  onRefresh: () => Promise<void>;
  onNotice: (n: NoticeState) => void;
};

const GEMINI_RATE_LIMITS_URL = "https://aistudio.google.com/rate-limit";
const GEMINI_API_KEY_URL = "https://aistudio.google.com/apikey";

const KEY_DOCS: Record<
  "gemini" | "openai" | "anthropic",
  { title: string; placeholder: string; note: string; link?: string; linkLabel?: string }
> = {
  gemini: {
    title: "Google Gemini",
    placeholder: "AIza…",
    note: "Supports a ₱0 Free Tier via Google AI Studio (RPM/TPM/RPD quotas apply).",
    link: GEMINI_API_KEY_URL,
    linkLabel: "Get Gemini API Key",
  },
  openai: {
    title: "OpenAI",
    placeholder: "sk-…",
    note: "Requires prepaid OpenAI API credits.",
  },
  anthropic: {
    title: "Anthropic Claude",
    placeholder: "sk-ant-…",
    note: "Requires Anthropic Console API credits.",
  },
};

function verificationBadgeTone(state: ProviderVerificationState | null): string {
  if (!state || state === "UNCONFIGURED") return "unconfigured";
  if (state === "AUTH_FAILED" || state === "PROVIDER_UNAVAILABLE") return "error";
  if (
    state === "FREE_QUOTA_EXHAUSTED" ||
    state === "PAID_REQUIRED" ||
    state === "REGION_UNAVAILABLE"
  ) {
    return "warning";
  }
  return "ready";
}

function formatRecognized(value: boolean | null | undefined): string {
  if (value === true) return "Yes";
  if (value === false) return "No";
  return "Unknown";
}

export function SettingsView({
  user,
  activeTab,
  onChangeTab,
  privacy,
  usage,
  readiness,
  providers,
  models,
  failover,
  events,
  onUseModelInChat,
  onRefresh,
  onNotice,
}: SettingsViewProps) {
  const [fbCategory, setFbCategory] = useState("general");
  const [fbMessage, setFbMessage] = useState("");
  const [confirmDeleteData, setConfirmDeleteData] = useState(false);

  const [keyStatuses, setKeyStatuses] = useState<ProviderKeyStatus[]>([]);
  const [keyDrafts, setKeyDrafts] = useState<Record<string, string>>({});
  const [savingKeyProvider, setSavingKeyProvider] = useState<string | null>(null);

  const [geminiSnapshot, setGeminiSnapshot] = useState<GeminiVerificationSnapshot | null>(null);
  const [geminiVerification, setGeminiVerification] =
    useState<ProviderVerificationResult | null>(null);
  const [providerVerifyResults, setProviderVerifyResults] = useState<
    Record<string, ProviderVerificationResult>
  >({});
  const [verifyingProvider, setVerifyingProvider] = useState<string | null>(null);

  const [freeConfig, setFreeConfig] = useState<FreeLLMAPIConfig | null>(null);
  const [freeEnabledDraft, setFreeEnabledDraft] = useState(false);
  const [freeBaseUrlDraft, setFreeBaseUrlDraft] = useState("http://localhost:3001/v1");
  const [freeKeyDraft, setFreeKeyDraft] = useState("");
  const [showFreeKey, setShowFreeKey] = useState(false);
  const [savingFreeConfig, setSavingFreeConfig] = useState(false);
  const [discoveringFree, setDiscoveringFree] = useState(false);

  async function refreshKeysAndGemini() {
    try {
      const [keys, snapshot, freeCfg] = await Promise.all([
        fetchProviderKeysApi(),
        fetchGeminiVerificationApi(),
        fetchFreeLLMAPIConfigApi(),
      ]);
      setKeyStatuses(keys);
      setGeminiSnapshot(snapshot);
      setGeminiVerification(snapshot.verification);
      setFreeConfig(freeCfg);
      setFreeEnabledDraft(freeCfg.enabled);
      setFreeBaseUrlDraft(freeCfg.base_url || "http://localhost:3001/v1");
    } catch {
      // Keep UI interactive even if snapshot fetch fails.
    }
  }

  useEffect(() => {
    let active = true;
    async function loadInitial() {
      try {
        const [keys, snapshot, freeCfg] = await Promise.all([
          fetchProviderKeysApi(),
          fetchGeminiVerificationApi(),
          fetchFreeLLMAPIConfigApi(),
        ]);
        if (!active) return;
        setKeyStatuses(keys);
        setGeminiSnapshot(snapshot);
        setGeminiVerification(snapshot.verification);
        setFreeConfig(freeCfg);
        setFreeEnabledDraft(freeCfg.enabled);
        setFreeBaseUrlDraft(freeCfg.base_url || "http://localhost:3001/v1");
      } catch {
        // Keep UI interactive even if snapshot fetch fails.
      }
    }
    void loadInitial();
    return () => {
      active = false;
    };
  }, []);

  async function handleSaveKey(pid: "gemini" | "openai" | "anthropic") {
    const val = (keyDrafts[pid] || "").trim();
    if (!val) return;
    setSavingKeyProvider(pid);
    try {
      const updated = await saveProviderKeyApi(pid, val);
      setKeyDrafts((prev) => ({ ...prev, [pid]: "" }));
      setKeyStatuses((prev) => prev.map((k) => (k.provider === pid ? updated : k)));
      await refreshKeysAndGemini();
      await onRefresh();
      onNotice({
        tone: "success",
        text: `${KEY_DOCS[pid].title} API key saved to .env (${updated.masked_hint}).`,
      });
    } catch (err) {
      onNotice({
        tone: "error",
        text: err instanceof Error ? err.message : "Failed to save API key.",
      });
    } finally {
      setSavingKeyProvider(null);
    }
  }

  async function handleRemoveKey(pid: "gemini" | "openai" | "anthropic") {
    setSavingKeyProvider(pid);
    try {
      const updated = await removeProviderKeyApi(pid);
      setKeyStatuses((prev) => prev.map((k) => (k.provider === pid ? updated : k)));
      await refreshKeysAndGemini();
      await onRefresh();
      onNotice({ tone: "info", text: `${KEY_DOCS[pid].title} API key removed from .env.` });
    } catch (err) {
      onNotice({
        tone: "error",
        text: err instanceof Error ? err.message : "Failed to remove API key.",
      });
    } finally {
      setSavingKeyProvider(null);
    }
  }

  async function handleVerifyProvider(pid: ProviderId) {
    setVerifyingProvider(pid);
    try {
      const result =
        pid === "gemini"
          ? await verifyGeminiProviderApi()
          : pid === "freellmapi"
            ? await verifyFreeLLMAPIProviderApi()
            : await verifyProviderApi(pid);
      if (pid === "gemini") {
        setGeminiVerification(result);
      } else if (pid === "freellmapi") {
        setFreeConfig((prev) =>
          prev
            ? { ...prev, verification: result, last_verified_at: result.last_verified_at }
            : prev
        );
      }
      setProviderVerifyResults((prev) => ({ ...prev, [pid]: result }));
      await onRefresh();
      onNotice({
        tone: result.model_catalog_retrieved ? "success" : "info",
        text: `${result.provider_display_name} (${result.state}): ${result.message}`,
      });
    } catch (err) {
      onNotice({
        tone: "error",
        text: err instanceof Error ? err.message : `Failed to verify ${pid}.`,
      });
    } finally {
      setVerifyingProvider(null);
    }
  }

  async function handleSaveFreeLLMConfig(e: React.FormEvent) {
    e.preventDefault();
    setSavingFreeConfig(true);
    try {
      const saved = await saveFreeLLMAPIConfigApi({
        enabled: freeEnabledDraft,
        base_url: freeBaseUrlDraft.trim() || "http://localhost:3001/v1",
        api_key: freeKeyDraft.trim() ? freeKeyDraft.trim() : undefined,
      });
      setFreeConfig(saved);
      setFreeEnabledDraft(saved.enabled);
      setFreeBaseUrlDraft(saved.base_url);
      setFreeKeyDraft("");
      await refreshKeysAndGemini();
      await onRefresh();
      onNotice({ tone: "success", text: "FreeLLMAPI gateway configuration saved." });
    } catch (err) {
      onNotice({
        tone: "error",
        text: err instanceof Error ? err.message : "Could not save FreeLLMAPI config.",
      });
    } finally {
      setSavingFreeConfig(false);
    }
  }

  async function handleDiscoverFreeModels() {
    setDiscoveringFree(true);
    try {
      const result = await discoverFreeLLMAPIModelsApi(false);
      setFreeConfig((prev) =>
        prev ? { ...prev, verification: result, last_verified_at: result.last_verified_at } : prev
      );
      setProviderVerifyResults((prev) => ({ ...prev, freellmapi: result }));
      await onRefresh();
      onNotice({
        tone: result.model_catalog_retrieved ? "success" : "info",
        text: result.message,
      });
    } catch (err) {
      onNotice({
        tone: "error",
        text: err instanceof Error ? err.message : "Could not discover FreeLLMAPI models.",
      });
    } finally {
      setDiscoveringFree(false);
    }
  }

  async function togglePrivacy(patch: Partial<PrivacySettings>) {
    try {
      await updatePrivacySettings(patch);
      await onRefresh();
      onNotice({ tone: "success", text: "Spending & privacy preference saved." });
    } catch (err) {
      onNotice({ tone: "error", text: err instanceof Error ? err.message : "Failed to save." });
    }
  }

  async function toggleFailover(patch: Partial<FailoverSettings>) {
    try {
      await updateFailoverSettings(patch);
      await onRefresh();
      onNotice({ tone: "success", text: "Failover policy updated." });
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
      onNotice({
        tone: "info",
        text: "All your operational conversations, memory, and documents were deleted.",
      });
    } catch (err) {
      onNotice({ tone: "error", text: err instanceof Error ? err.message : "Deletion failed." });
    }
  }

  return (
    <section className="secondary-view" aria-labelledby="settings-heading">
      <header className="view-header">
        <div>
          <h2 id="settings-heading" className="view-title">
            Workspace Settings
          </h2>
          <p className="view-subtitle">
            Manage server-side <code className="mono">.env</code> API keys, provider verification,
            model catalog, automatic failover, and spending protection.
          </p>
        </div>

        <div className="settings-tabs" role="tablist" aria-label="Settings sections">
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === "keys"}
            className={`settings-tab ${activeTab === "keys" ? "active" : ""}`}
            onClick={() => onChangeTab("keys")}
          >
            Providers & Keys
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === "models"}
            className={`settings-tab ${activeTab === "models" ? "active" : ""}`}
            onClick={() => onChangeTab("models")}
          >
            Models & Failover
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === "account"}
            className={`settings-tab ${activeTab === "account" ? "active" : ""}`}
            onClick={() => onChangeTab("account")}
          >
            Spending & Account
          </button>
        </div>
      </header>

      {activeTab === "keys" && (
        <>
          <div className="panel-card">
            <div className="info-card-top">
              <h3 className="card-heading">Server-Side API Keys (.env)</h3>
              <span className="mono-badge">Saved server-side only</span>
            </div>
            <p className="muted-copy">
              Paste your key once to write it directly into the backend <code className="mono">.env</code>{" "}
              file and activate it immediately. Raw keys are never returned to the browser.
            </p>

            <div className="key-cards-grid">
              {(["gemini", "openai", "anthropic"] as const).map((pid) => {
                const status = keyStatuses.find((k) => k.provider === pid);
                const meta = KEY_DOCS[pid];
                const busy = savingKeyProvider === pid;
                const verifying = verifyingProvider === pid;
                const verifyInfo =
                  pid === "gemini"
                    ? providerVerifyResults.gemini || geminiVerification
                    : providerVerifyResults[pid];
                const firstLiveModel =
                  models.find(
                    (m) =>
                      m.provider === pid &&
                      m.dimensions?.auth_valid === true &&
                      m.dimensions?.model_exists === true
                  ) || models.find((m) => m.provider === pid);

                return (
                  <div key={pid} className="key-card">
                    <div className="info-card-top">
                      <strong>{meta.title}</strong>
                      <span className={`state-pill ${status?.configured ? "ready" : "unconfigured"}`}>
                        {status?.configured ? `Set (${status.masked_hint})` : "Not set"}
                      </span>
                    </div>
                    <p className="muted-copy">{meta.note}</p>
                    <div className="key-input-row">
                      <label htmlFor={`key-input-${pid}`} className="sr-only">
                        {meta.title} API Key
                      </label>
                      <input
                        id={`key-input-${pid}`}
                        type="password"
                        autoComplete="off"
                        className="key-input mono"
                        placeholder={status?.configured ? "Replace key…" : meta.placeholder}
                        value={keyDrafts[pid] || ""}
                        disabled={busy}
                        onChange={(e) =>
                          setKeyDrafts((prev) => ({ ...prev, [pid]: e.target.value }))
                        }
                      />
                      <button
                        type="button"
                        className="secondary-btn compact"
                        disabled={busy || !(keyDrafts[pid] || "").trim()}
                        onClick={() => void handleSaveKey(pid)}
                      >
                        <KeyRound size={13} aria-hidden="true" />
                        <span>Save</span>
                      </button>
                      {status?.configured && (
                        <button
                          type="button"
                          className="row-action-btn danger"
                          aria-label={`Remove ${meta.title} API key`}
                          disabled={busy}
                          onClick={() => void handleRemoveKey(pid)}
                        >
                          <Trash2 size={13} aria-hidden="true" />
                        </button>
                      )}
                    </div>

                    <div className="key-verify-actions">
                      <button
                        type="button"
                        className="secondary-btn compact"
                        disabled={!status?.configured || verifying}
                        onClick={() => void handleVerifyProvider(pid)}
                      >
                        {verifying ? "Verifying…" : "Verify & Sync Models"}
                      </button>
                      {firstLiveModel && verifyInfo?.model_catalog_retrieved && (
                        <button
                          type="button"
                          className="send-btn compact"
                          onClick={() => onUseModelInChat(pid, firstLiveModel.model_id)}
                        >
                          Use in Chat
                        </button>
                      )}
                    </div>

                    {verifyInfo && (
                      <div className="key-verify-summary mono">
                        {verifyInfo.api_connection} ·{" "}
                        {verifyInfo.available_generation_models.length} model(s)
                      </div>
                    )}

                    {meta.link && (
                      <a
                        href={meta.link}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="external-link"
                      >
                        <span>{meta.linkLabel}</span>
                        <ExternalLink size={12} aria-hidden="true" />
                      </a>
                    )}
                  </div>
                );
              })}
            </div>
          </div>

          <div className="panel-card">
            <h3 className="card-heading">Spending & Model Access Permissions</h3>
            <p className="muted-copy">
              QORVEX blocks paid and unverified models by default (₱0 protection). Enable the mode
              you want below after verifying your provider key above.
            </p>
            <div className="toggle-grid">
              <label className="checkbox-inline">
                <input
                  type="checkbox"
                  checked={privacy.allow_unverified_free}
                  onChange={(e) => void togglePrivacy({ allow_unverified_free: e.target.checked })}
                />
                <span>Allow unverified free-tier models (recommended for Google Gemini free tier)</span>
              </label>
              <label className="checkbox-inline">
                <input
                  type="checkbox"
                  checked={privacy.allow_paid_requests}
                  onChange={(e) => void togglePrivacy({ allow_paid_requests: e.target.checked })}
                />
                <span>Authorize paid API requests (required for OpenAI, Anthropic, or Gemini Pro)</span>
              </label>
            </div>
          </div>

          <div className="panel-card" aria-labelledby="freellmapi-heading">
            <div className="provider-verify-header">
              <div>
                <h3 id="freellmapi-heading" className="card-heading">
                  FreeLLMAPI Gateway
                </h3>
                <p className="muted-copy">
                  Connect to your local FreeLLMAPI router (<code className="mono">http://localhost:3001/v1</code>).
                  Manage upstream provider keys inside the FreeLLMAPI dashboard and paste your unified key below.
                </p>
              </div>
              <div className="provider-verify-actions">
                <span
                  className={`state-pill ${verificationBadgeTone(
                    (providerVerifyResults.freellmapi || freeConfig?.verification)?.state ?? null
                  )}`}
                >
                  {(providerVerifyResults.freellmapi || freeConfig?.verification)?.state ??
                    (freeConfig?.configured ? (freeConfig.enabled ? "UNVERIFIED" : "DISABLED") : "UNCONFIGURED")}
                </span>
              </div>
            </div>

            <form className="inline-form" onSubmit={(e) => void handleSaveFreeLLMConfig(e)}>
              <label className="checkbox-inline">
                <input
                  type="checkbox"
                  checked={freeEnabledDraft}
                  onChange={(e) => setFreeEnabledDraft(e.target.checked)}
                />
                <span>Enable FreeLLMAPI gateway integration</span>
              </label>

              <div className="apply-path-grid">
                <label className="field-group">
                  <span>Base URL</span>
                  <input
                    type="url"
                    value={freeBaseUrlDraft}
                    placeholder="http://localhost:3001/v1"
                    onChange={(e) => setFreeBaseUrlDraft(e.target.value)}
                  />
                </label>

                <label className="field-group">
                  <span>
                    Unified API Key{" "}
                    {freeConfig?.configured && freeConfig.masked_hint
                      ? `(${freeConfig.masked_hint})`
                      : "(not set)"}
                  </span>
                  <div className="key-input-row">
                    <input
                      type={showFreeKey ? "text" : "password"}
                      autoComplete="off"
                      className="key-input mono"
                      placeholder={
                        freeConfig?.configured ? "Replace unified key…" : "freellmapi-…"
                      }
                      value={freeKeyDraft}
                      onChange={(e) => setFreeKeyDraft(e.target.value)}
                    />
                    <button
                      type="button"
                      className="row-action-btn"
                      aria-label={showFreeKey ? "Hide FreeLLMAPI key" : "Show FreeLLMAPI key"}
                      onClick={() => setShowFreeKey((prev) => !prev)}
                    >
                      {showFreeKey ? (
                        <EyeOff size={14} aria-hidden="true" />
                      ) : (
                        <Eye size={14} aria-hidden="true" />
                      )}
                    </button>
                  </div>
                </label>
              </div>

              <div className="key-verify-actions">
                <button type="submit" className="primary-btn compact" disabled={savingFreeConfig}>
                  <KeyRound size={13} aria-hidden="true" />
                  <span>{savingFreeConfig ? "Saving…" : "Save Configuration"}</span>
                </button>
                <button
                  type="button"
                  className="secondary-btn compact"
                  disabled={verifyingProvider === "freellmapi"}
                  onClick={() => void handleVerifyProvider("freellmapi")}
                >
                  <Network size={13} aria-hidden="true" />
                  <span>
                    {verifyingProvider === "freellmapi" ? "Verifying…" : "Verify Connection"}
                  </span>
                </button>
                <button
                  type="button"
                  className="secondary-btn compact"
                  disabled={discoveringFree}
                  onClick={() => void handleDiscoverFreeModels()}
                >
                  <RefreshCw size={13} aria-hidden="true" />
                  <span>{discoveringFree ? "Discovering…" : "Discover Models"}</span>
                </button>
                <button
                  type="button"
                  className="send-btn compact"
                  onClick={() => onUseModelInChat("freellmapi", "freellmapi:auto")}
                >
                  Use Gateway Auto
                </button>
              </div>
            </form>

            {(providerVerifyResults.freellmapi || freeConfig?.verification) && (
              <dl className="inspector-list verification-list" style={{ marginTop: 8 }}>
                <div className="inspector-row">
                  <dt>Connection</dt>
                  <dd className="mono">
                    {(providerVerifyResults.freellmapi || freeConfig?.verification)?.api_connection}
                  </dd>
                </div>
                <div className="inspector-row">
                  <dt>Quota &amp; routes</dt>
                  <dd className="mono">
                    {(providerVerifyResults.freellmapi || freeConfig?.verification)?.quota_status}
                  </dd>
                </div>
                <div className="inspector-row">
                  <dt>Last verification</dt>
                  <dd className="mono tabular">
                    {(providerVerifyResults.freellmapi || freeConfig?.verification)
                      ?.last_verified_at ||
                      freeConfig?.last_verified_at ||
                      "Not yet verified"}
                  </dd>
                </div>
              </dl>
            )}

            <div className="provider-verify-footer">
              <a
                href={freeConfig?.dashboard_url || "http://localhost:3001"}
                target="_blank"
                rel="noopener noreferrer"
                className="external-link"
              >
                <span>Open FreeLLMAPI Dashboard (Manage Upstream Keys)</span>
                <ExternalLink size={13} aria-hidden="true" />
              </a>
            </div>
          </div>

          <div className="panel-card" aria-labelledby="gemini-verify-heading">
            <div className="provider-verify-header">
              <div>
                <h3 id="gemini-verify-heading" className="card-heading">
                  Google Gemini Verification
                </h3>
                <p className="muted-copy">
                  Metadata-only check via <code className="mono">GET /v1beta/models</code>. Makes zero
                  generation requests, consumes zero tokens, and never changes spending permissions.
                </p>
              </div>
              <div className="provider-verify-actions">
                <span
                  className={`state-pill ${verificationBadgeTone(geminiVerification?.state ?? null)}`}
                >
                  {geminiVerification?.state ??
                    (geminiSnapshot?.configured ? "UNVERIFIED" : "UNCONFIGURED")}
                </span>
                <button
                  type="button"
                  className="secondary-btn"
                  onClick={() => void handleVerifyProvider("gemini")}
                  disabled={verifyingProvider === "gemini"}
                >
                  {verifyingProvider === "gemini" ? "Verifying…" : "Verify Provider"}
                </button>
              </div>
            </div>

            {geminiVerification ? (
              <>
                <dl className="inspector-list verification-list">
                  <div className="inspector-row">
                    <dt>API key recognized</dt>
                    <dd className="mono">{formatRecognized(geminiVerification.api_key_recognized)}</dd>
                  </div>
                  <div className="inspector-row">
                    <dt>API connection</dt>
                    <dd className="mono">{geminiVerification.api_connection}</dd>
                  </div>
                  {geminiVerification.http_status !== null && (
                    <div className="inspector-row">
                      <dt>HTTP status</dt>
                      <dd className="mono tabular">{geminiVerification.http_status}</dd>
                    </div>
                  )}
                  <div className="inspector-row">
                    <dt>Model catalog</dt>
                    <dd className="mono">
                      {geminiVerification.model_catalog_retrieved
                        ? `Retrieved (${geminiVerification.total_models_returned} total)`
                        : "Not retrieved"}
                    </dd>
                  </div>
                  <div className="inspector-row">
                    <dt>Available generation models</dt>
                    <dd className="mono tabular">
                      {geminiVerification.available_generation_models.length}
                      {geminiVerification.non_generation_model_count > 0
                        ? ` (${geminiVerification.non_generation_model_count} without generateContent excluded)`
                        : ""}
                    </dd>
                  </div>
                  <div className="inspector-row">
                    <dt>Free-tier eligibility</dt>
                    <dd className="mono">{geminiVerification.free_tier_eligibility}</dd>
                  </div>
                  <div className="inspector-row">
                    <dt>Current quota status</dt>
                    <dd className="mono">{geminiVerification.quota_status}</dd>
                  </div>
                  <div className="inspector-row">
                    <dt>Generation</dt>
                    <dd className="mono">{geminiVerification.generation_status}</dd>
                  </div>
                  <div className="inspector-row">
                    <dt>Paid billing</dt>
                    <dd className="mono">{geminiVerification.paid_billing_status}</dd>
                  </div>
                  <div className="inspector-row">
                    <dt>Spending authorization</dt>
                    <dd className="mono">{privacy.allow_paid_requests ? "Enabled" : "Disabled"}</dd>
                  </div>
                  <div className="inspector-row">
                    <dt>Last successful verification</dt>
                    <dd className="mono tabular">
                      {geminiVerification.last_verified_at || "Not yet verified"}
                    </dd>
                  </div>
                </dl>

                <p className="muted-copy">{geminiVerification.message}</p>

                {geminiVerification.available_generation_models.length > 0 && (
                  <div className="verified-models-list" aria-label="Verified Gemini generation models">
                    {geminiVerification.available_generation_models.map((item) => (
                      <div key={item.model_id} className="verified-model-row">
                        <span className="mono-key">{item.model_id}</span>
                        <span className="mono verified-model-methods">
                          {item.supported_generation_methods.join(", ")}
                        </span>
                      </div>
                    ))}
                  </div>
                )}
              </>
            ) : (
              <dl className="inspector-list verification-list">
                <div className="inspector-row">
                  <dt>Server key configured</dt>
                  <dd className="mono">{geminiSnapshot?.configured ? "Yes" : "No"}</dd>
                </div>
                <div className="inspector-row">
                  <dt>Generation</dt>
                  <dd className="mono">Not tested</dd>
                </div>
                <div className="inspector-row">
                  <dt>Spending authorization</dt>
                  <dd className="mono">{privacy.allow_paid_requests ? "Enabled" : "Disabled"}</dd>
                </div>
              </dl>
            )}

            <div className="provider-verify-footer">
              <a
                href={
                  geminiVerification?.rate_limits_dashboard_url ||
                  geminiSnapshot?.rate_limits_dashboard_url ||
                  GEMINI_RATE_LIMITS_URL
                }
                target="_blank"
                rel="noopener noreferrer"
                className="external-link"
              >
                <span>Google AI Studio Rate Limits</span>
                <ExternalLink size={13} aria-hidden="true" />
              </a>
            </div>
          </div>
        </>
      )}

      {activeTab === "models" && (
        <>
          <div className="card-grid">
            {providers.map((p) => (
              <div key={p.provider} className="info-card">
                <div className="info-card-top">
                  <strong className="info-card-title">{p.display_name}</strong>
                  <span className={`state-pill ${p.free_tier_available ? "ready" : "unconfigured"}`}>
                    {p.free_tier_available ? "Free Tier" : "Paid API"}
                  </span>
                </div>
                <p className="info-card-desc">{p.billing_summary}</p>
                <div className="info-card-meta">Env: {p.env_var}</div>
              </div>
            ))}
          </div>

          <div className="panel-card">
            <h3 className="card-heading">Automatic Failover Controls</h3>
            <div className="toggle-grid">
              <label className="checkbox-inline">
                <input
                  type="checkbox"
                  checked={failover.enabled}
                  onChange={(e) => void toggleFailover({ enabled: e.target.checked })}
                />
                <span>Automatic failover enabled</span>
              </label>
              <label className="checkbox-inline">
                <input
                  type="checkbox"
                  checked={failover.allow_cross_provider}
                  onChange={(e) => void toggleFailover({ allow_cross_provider: e.target.checked })}
                />
                <span>Allow cross-provider switching</span>
              </label>
              <label className="checkbox-inline">
                <input
                  type="checkbox"
                  checked={failover.allow_paid_fallback}
                  onChange={(e) => void toggleFailover({ allow_paid_fallback: e.target.checked })}
                />
                <span>Allow paid fallback (default OFF for ₱0 protection)</span>
              </label>
            </div>
          </div>

          <div className="panel-card">
            <h3 className="card-heading">Model Catalog ({models.length} models)</h3>
            <div className="list-surface">
              {models.map((m) => {
                const status = getModelDisplayStatus(m, privacy);
                return (
                  <div key={m.model_id} className="list-row">
                    <div>
                      <strong>{m.display_name}</strong>{" "}
                      <span className="mono-badge">{m.model_id}</span>{" "}
                      <span className="cost-tag">{m.cost_classification}</span>
                    </div>
                    <div className="model-row-actions">
                      <span
                        className={`state-pill ${
                          status.tone === "ready"
                            ? "ready"
                            : status.tone === "warning"
                              ? "warning"
                              : "unconfigured"
                        }`}
                      >
                        {status.label}
                      </span>
                      <button
                        type="button"
                        className="secondary-btn compact"
                        onClick={() => onUseModelInChat(m.provider, m.model_id)}
                      >
                        Use in Chat
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>

          <div className="panel-card">
            <h3 className="card-heading">Failover Event Log ({events.length})</h3>
            {events.length === 0 ? (
              <p className="muted-copy">No model failover switches recorded yet.</p>
            ) : (
              <div className="list-surface">
                {events.map((ev) => (
                  <div key={ev.event_id} className="list-row">
                    <div>
                      <strong>
                        {ev.original_model} → {ev.replacement_model || "None"}
                      </strong>
                      <div className="muted-copy">{ev.user_notice}</div>
                    </div>
                    <span className="mono-badge">{ev.failure_class}</span>
                  </div>
                ))}
              </div>
            )}
          </div>
        </>
      )}

      {activeTab === "account" && (
        <>
          <div className="panel-card">
            <h3 className="card-heading">Spending & Privacy Controls</h3>
            <p className="muted-copy">
              Signed in as <strong>{user.email}</strong> ({user.user_id.slice(0, 8)}).
            </p>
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
                <span>Allow unverified free-tier models (e.g. Google Gemini free tier)</span>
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
                        {info.configured ? "Key Set" : "Unconfigured"}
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
              QORVEX is in controlled beta. AI-generated answers and code suggestions may contain
              errors; always review diffs before saving.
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
        </>
      )}
    </section>
  );
}
