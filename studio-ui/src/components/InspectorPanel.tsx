import type { ApiStatus, Conversation } from "../types";

type InspectorPanelProps = {
  activeConversation: Conversation | null;
  messageCount: number;
  provider: string;
  providers: string[];
  apiStatus: ApiStatus;
};

export function InspectorPanel({
  activeConversation,
  messageCount,
  provider,
  providers,
  apiStatus,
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
            <dt>Selected Provider</dt>
            <dd className="mono">{provider || "None"}</dd>
          </div>
        </dl>
      </div>

      <div className="inspector-group">
        <h2 className="inspector-heading">Runtime</h2>
        <dl className="inspector-list">
          <div className="inspector-row">
            <dt>Backend API</dt>
            <dd className="mono">{apiStatus}</dd>
          </div>
          <div className="inspector-row">
            <dt>Persistence</dt>
            <dd>Supabase</dd>
          </div>
          <div className="inspector-row">
            <dt>Registered Providers</dt>
            <dd className="mono tabular">{providers.length}</dd>
          </div>
        </dl>
      </div>

      <div className="inspector-group">
        <h2 className="inspector-heading">Architecture</h2>
        <p className="inspector-note">
          Target providers: OpenAI, Anthropic Claude, and Google Gemini. Canonical
          history stays in QORVEX across model switches.
        </p>
      </div>
    </aside>
  );
}
