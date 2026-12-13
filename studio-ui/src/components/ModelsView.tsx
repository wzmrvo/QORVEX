import { updateFailoverSettings } from "../api";
import type {
  FailoverEvent,
  FailoverSettings,
  ModelEntry,
  NoticeState,
  ProviderDef,
} from "../types";

type ModelsViewProps = {
  providers: ProviderDef[];
  models: ModelEntry[];
  failover: FailoverSettings;
  events: FailoverEvent[];
  onRefresh: () => Promise<void>;
  onNotice: (n: NoticeState) => void;
};

export function ModelsView({
  providers,
  models,
  failover,
  events,
  onRefresh,
  onNotice,
}: ModelsViewProps) {
  async function toggleSetting(patch: Partial<FailoverSettings>) {
    try {
      await updateFailoverSettings(patch);
      await onRefresh();
      onNotice({ tone: "success", text: "Failover policy updated." });
    } catch (err) {
      onNotice({ tone: "error", text: err instanceof Error ? err.message : "Failed to save." });
    }
  }

  return (
    <section className="secondary-view" aria-labelledby="models-heading">
      <header className="view-header">
        <div>
          <h2 id="models-heading" className="view-title">
            Provider Catalog & Failover Policy
          </h2>
          <p className="view-subtitle">
            Primary official providers: OpenAI, Anthropic Claude, and Google Gemini. Meta AI and
            Local Llama are deferred and excluded from active generation.
          </p>
        </div>
      </header>

      <div className="card-grid">
        {providers.map((p) => (
          <div key={p.provider} className="info-card">
            <div className="info-card-top">
              <strong className="info-card-title">{p.display_name}</strong>
              <span className={`state-pill ${p.free_tier_available ? "ready" : "unconfigured"}`}>
                {p.free_tier_available ? "FREE TIER" : "PAID API"}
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
              onChange={(e) => void toggleSetting({ enabled: e.target.checked })}
            />
            <span>Automatic failover enabled</span>
          </label>
          <label className="checkbox-inline">
            <input
              type="checkbox"
              checked={failover.allow_cross_provider}
              onChange={(e) => void toggleSetting({ allow_cross_provider: e.target.checked })}
            />
            <span>Allow cross-provider switching</span>
          </label>
          <label className="checkbox-inline">
            <input
              type="checkbox"
              checked={failover.allow_paid_fallback}
              onChange={(e) => void toggleSetting({ allow_paid_fallback: e.target.checked })}
            />
            <span>Allow paid fallback (default OFF for ₱0 protection)</span>
          </label>
        </div>
      </div>

      <div className="panel-card">
        <h3 className="card-heading">Model Catalog ({models.length} models)</h3>
        <div className="list-surface">
          {models.map((m) => (
            <div key={m.model_id} className="list-row">
              <div>
                <strong>{m.display_name}</strong>{" "}
                <span className="mono-badge">{m.model_id}</span>{" "}
                <span className="cost-tag">{m.cost_classification}</span>
              </div>
              <div className="list-row-desc">
                <span
                  className={`state-pill ${
                    m.access_status === "FREE_AVAILABLE" || m.access_status === "PAID_CONFIGURED"
                      ? "ready"
                      : "unconfigured"
                  }`}
                >
                  {m.access_status}
                </span>
              </div>
            </div>
          ))}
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
    </section>
  );
}
