import type { ApiStatus, Conversation, FailoverSettings, PrivacySettings } from "../types";

type InspectorPanelProps = {
  activeConversation: Conversation | null;
  messageCount: number;
  provider: string;
  modelId: string;
  apiStatus: ApiStatus;
  failover: FailoverSettings;
  privacy: PrivacySettings;
};

export function InspectorPanel({
  activeConversation,
  messageCount,
  provider,
  modelId,
  apiStatus,
  failover,
  privacy,
}: InspectorPanelProps) {
  return (
    <aside className="inspector" aria-label="Session telemetry">
      <div className="inspector-group">
        <h2 className="inspector-heading">Active Session</h2>
        <dl className="inspector-list">
          <div className="inspector-row">
            <dt>Conversation</dt>
            <dd title={activeConversation?.title || "New conversation"}>
              {activeConversation ? activeConversation.title : "New conversation"}
            </dd>
          </div>
          <div className="inspector-row">
            <dt>Session ID</dt>
            <dd className="mono">
              {activeConversation ? activeConversation.id.slice(0, 8) : "—"}
            </dd>
          </div>
          <div className="inspector-row">
            <dt>Messages</dt>
            <dd className="mono tabular">{messageCount}</dd>
          </div>
          <div className="inspector-row">
            <dt>Provider</dt>
            <dd className="mono">{provider || "None"}</dd>
          </div>
          <div className="inspector-row">
            <dt>Model</dt>
            <dd className="mono">{modelId || "—"}</dd>
          </div>
        </dl>
      </div>

      <div className="inspector-group">
        <h2 className="inspector-heading">Protection & Routing</h2>
        <dl className="inspector-list">
          <div className="inspector-row">
            <dt>Backend API</dt>
            <dd className="mono">{apiStatus}</dd>
          </div>
          <div className="inspector-row">
            <dt>Failover</dt>
            <dd className="mono">{failover.enabled ? "Enabled" : "Off"}</dd>
          </div>
          <div className="inspector-row">
            <dt>Paid Spend</dt>
            <dd className="mono">{privacy.allow_paid_requests ? "Authorized" : "Blocked (₱0)"}</dd>
          </div>
        </dl>
      </div>
    </aside>
  );
}
