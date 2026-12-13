import { useEffect, useState } from "react";
import { Check, Eye, EyeOff, Plug, Plus, RefreshCw, Search, Trash2, X } from "lucide-react";
import {
  createConnectorApi,
  deleteConnectorApi,
  fetchConnectorsCatalogApi,
  updateConnectorApi,
  verifyConnectorApi,
} from "../api";
import type { ConnectorCatalogItem, ConnectorItem, NoticeState } from "../types";

type ConnectorsViewProps = {
  connectors: ConnectorItem[];
  onRefresh: () => Promise<void>;
  onNotice: (n: NoticeState) => void;
};

export function ConnectorsView({ connectors, onRefresh, onNotice }: ConnectorsViewProps) {
  const [tab, setTab] = useState<"connected" | "catalog">("connected");
  const [catalog, setCatalog] = useState<ConnectorCatalogItem[]>([]);
  const [search, setSearch] = useState("");
  const [confirmRemoveId, setConfirmRemoveId] = useState<string | null>(null);
  const [verifyingId, setVerifyingId] = useState<string | null>(null);

  const [modalOpen, setModalOpen] = useState<"add" | "edit" | null>(null);
  const [editingConn, setEditingConn] = useState<ConnectorItem | null>(null);
  const [selectedCatalogItem, setSelectedCatalogItem] = useState<ConnectorCatalogItem | null>(null);

  const [name, setName] = useState("");
  const [endpointUrl, setEndpointUrl] = useState("");
  const [scopesText, setScopesText] = useState("");
  const [credentialDraft, setCredentialDraft] = useState("");
  const [showCred, setShowCred] = useState(false);
  const [approvedActions, setApprovedActions] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let active = true;
    fetchConnectorsCatalogApi()
      .then((items) => {
        if (active) setCatalog(items);
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, []);

  const q = search.trim().toLowerCase();
  const visibleConnected = connectors.filter(
    (c) => !q || c.name.toLowerCase().includes(q) || c.connector_type.toLowerCase().includes(q)
  );
  const visibleCatalog = catalog.filter(
    (c) => !q || c.name.toLowerCase().includes(q) || c.description.toLowerCase().includes(q)
  );

  function openAddFromCatalog(item: ConnectorCatalogItem) {
    setEditingConn(null);
    setSelectedCatalogItem(item);
    setName(item.name);
    setEndpointUrl(item.default_endpoint);
    setScopesText(item.default_scopes.join(", "));
    setCredentialDraft("");
    setApprovedActions([]);
    setShowCred(false);
    setModalOpen("add");
  }

  function openEditConnector(conn: ConnectorItem) {
    setEditingConn(conn);
    setSelectedCatalogItem(null);
    setName(conn.name);
    setEndpointUrl(conn.endpoint_url);
    setScopesText(conn.scopes.join(", "));
    setCredentialDraft("");
    setApprovedActions(conn.approved_actions);
    setShowCred(false);
    setModalOpen("edit");
  }

  async function handleSaveConnector(e: React.FormEvent) {
    e.preventDefault();
    if (!name.trim() || busy) return;
    setBusy(true);
    const parsedScopes = scopesText.split(",").map((s) => s.trim()).filter(Boolean);
    try {
      if (modalOpen === "edit" && editingConn) {
        await updateConnectorApi(editingConn.id, {
          name: name.trim(),
          endpoint_url: endpointUrl.trim(),
          scopes: parsedScopes,
          approved_actions: approvedActions,
          credential: credentialDraft.trim() ? credentialDraft.trim() : undefined,
        });
        onNotice({ tone: "success", text: `Updated connector "${name.trim()}".` });
      } else if (selectedCatalogItem) {
        await createConnectorApi({
          slug: selectedCatalogItem.slug,
          name: name.trim(),
          connector_type: selectedCatalogItem.connector_type,
          auth_type: selectedCatalogItem.auth_type,
          endpoint_url: endpointUrl.trim(),
          scopes: parsedScopes,
          approved_actions: approvedActions,
          available_tools: selectedCatalogItem.actions,
          credential: credentialDraft.trim() || undefined,
          enabled: true,
        });
        setTab("connected");
        onNotice({ tone: "success", text: `Added connector "${name.trim()}".` });
      }
      await onRefresh();
      setModalOpen(null);
    } catch (err) {
      onNotice({ tone: "error", text: err instanceof Error ? err.message : "Could not save connector." });
    } finally {
      setBusy(false);
    }
  }

  async function handleVerify(conn: ConnectorItem) {
    setVerifyingId(conn.id);
    try {
      const updated = await verifyConnectorApi(conn.id);
      await onRefresh();
      onNotice({
        tone: updated.status === "connected" ? "success" : "info",
        text: updated.status_message || `${conn.name}: ${updated.status}`,
      });
    } catch (err) {
      onNotice({ tone: "error", text: err instanceof Error ? err.message : "Verification failed." });
    } finally {
      setVerifyingId(null);
    }
  }

  return (
    <section className="secondary-view" aria-labelledby="connectors-heading">
      <header className="view-header">
        <div>
          <h2 id="connectors-heading" className="view-title">
            Connectors &amp; MCP Integrations
          </h2>
          <p className="view-subtitle">
            Connect external accounts, REST APIs, and MCP servers. Credentials remain encrypted/isolated on the backend and mutating actions require explicit approval.
          </p>
        </div>
        <button
          type="button"
          className="primary-btn"
          onClick={() => {
            if (catalog[0]) openAddFromCatalog(catalog[0]);
            else setTab("catalog");
          }}
        >
          <Plus size={14} aria-hidden="true" />
          <span>Add Connector</span>
        </button>
      </header>

      <div className="panel-card">
        <div className="memory-filter-bar">
          <div className="settings-tabs" role="tablist">
            <button
              type="button"
              role="tab"
              aria-selected={tab === "connected"}
              className={`settings-tab ${tab === "connected" ? "active" : ""}`}
              onClick={() => setTab("connected")}
            >
              Connected ({connectors.length})
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={tab === "catalog"}
              className={`settings-tab ${tab === "catalog" ? "active" : ""}`}
              onClick={() => setTab("catalog")}
            >
              Available Connectors ({catalog.length})
            </button>
          </div>

          <div className="history-search-wrap memory-search-wrap">
            <Search size={13} className="history-search-icon" aria-hidden="true" />
            <input
              type="search"
              className="history-search-input"
              placeholder="Search connectors…"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
          </div>
        </div>

        {tab === "connected" ? (
          visibleConnected.length === 0 ? (
            <p className="muted-copy">
              No connectors configured yet. Switch to Available Connectors to add GitHub, Obsidian, REST API, or MCP servers.
            </p>
          ) : (
            <div className="stack-list">
              {visibleConnected.map((conn) => (
                <div key={conn.id} className="stack-row memory-entry-row">
                  <div className="stack-row-info">
                    <div className="memory-badge-row">
                      <Plug size={14} aria-hidden="true" />
                      <strong>{conn.name}</strong>
                      <span className="mono-badge">{conn.auth_type}</span>
                      {conn.credential_configured && conn.masked_hint && (
                        <span className="mono-badge">Key: {conn.masked_hint}</span>
                      )}
                      <span
                        className={`state-pill ${
                          conn.status === "connected"
                            ? "ready"
                            : conn.status === "auth_failed" || conn.status === "error"
                              ? "error"
                              : "unconfigured"
                        }`}
                      >
                        {conn.status.toUpperCase()}
                      </span>
                    </div>
                    {conn.status_message && <p className="muted-copy">{conn.status_message}</p>}
                    {conn.available_tools.length > 0 && (
                      <div className="memory-tags-row">
                        {conn.available_tools.map((t) => (
                          <span key={t.name} className="memory-tag-chip mono">
                            {t.name}
                            {t.mutating && !conn.approved_actions.includes(t.name) ? " (approval req)" : ""}
                          </span>
                        ))}
                      </div>
                    )}
                  </div>

                  <div className="row-actions always">
                    <button
                      type="button"
                      className="secondary-btn compact"
                      disabled={verifyingId === conn.id}
                      onClick={() => void handleVerify(conn)}
                    >
                      <RefreshCw size={12} aria-hidden="true" />
                      <span>{verifyingId === conn.id ? "Testing…" : "Verify"}</span>
                    </button>
                    <button
                      type="button"
                      className="secondary-btn compact"
                      onClick={() => openEditConnector(conn)}
                    >
                      Configure
                    </button>
                    {confirmRemoveId === conn.id ? (
                      <div className="delete-confirm-actions">
                        <button
                          type="button"
                          className="inline-confirm-btn danger"
                          onClick={() =>
                            void deleteConnectorApi(conn.id).then(() => {
                              setConfirmRemoveId(null);
                              return onRefresh();
                            })
                          }
                        >
                          Disconnect
                        </button>
                        <button
                          type="button"
                          className="inline-confirm-btn"
                          onClick={() => setConfirmRemoveId(null)}
                        >
                          Cancel
                        </button>
                      </div>
                    ) : (
                      <button
                        type="button"
                        className="row-action-btn danger"
                        aria-label={`Disconnect ${conn.name}`}
                        onClick={() => setConfirmRemoveId(conn.id)}
                      >
                        <Trash2 size={13} aria-hidden="true" />
                      </button>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )
        ) : (
          <div className="stack-list">
            {visibleCatalog.map((item) => (
              <div key={item.slug} className="stack-row memory-entry-row">
                <div className="stack-row-info">
                  <div className="memory-badge-row">
                    <strong>{item.name}</strong>
                    <span className="mono-badge">{item.auth_type}</span>
                  </div>
                  <p className="muted-copy">{item.description}</p>
                </div>
                <div className="row-actions always">
                  <button
                    type="button"
                    className="primary-btn compact"
                    onClick={() => openAddFromCatalog(item)}
                  >
                    <Check size={13} aria-hidden="true" />
                    <span>Connect</span>
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {modalOpen && (
        <div
          className="modal-backdrop"
          role="dialog"
          aria-modal="true"
          onClick={(e) => {
            if (e.target === e.currentTarget) setModalOpen(null);
          }}
        >
          <div className="modal-card modal-card-wide">
            <div className="modal-header">
              <div className="modal-title-wrap">
                <Plug size={17} aria-hidden="true" />
                <h3 className="modal-title">
                  {modalOpen === "edit" ? `Configure ${editingConn?.name}` : "Configure Connector"}
                </h3>
              </div>
              <button
                type="button"
                className="icon-btn"
                aria-label="Close modal"
                onClick={() => setModalOpen(null)}
              >
                <X size={16} aria-hidden="true" />
              </button>
            </div>

            <form className="inline-form" onSubmit={(e) => void handleSaveConnector(e)}>
              <label className="field-group">
                <span>Connector Name</span>
                <input
                  type="text"
                  required
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                />
              </label>

              <label className="field-group">
                <span>Endpoint URL (optional for local connectors)</span>
                <input
                  type="text"
                  className="mono"
                  placeholder="https://… or http://localhost:3100/mcp"
                  value={endpointUrl}
                  onChange={(e) => setEndpointUrl(e.target.value)}
                />
              </label>

              {(editingConn?.auth_type || selectedCatalogItem?.auth_type) !== "local" && (
                <label className="field-group">
                  <span>
                    API Key / OAuth Access Token{" "}
                    {editingConn?.credential_configured && editingConn.masked_hint
                      ? `(${editingConn.masked_hint})`
                      : "(stored server-side only)"}
                  </span>
                  <div className="key-input-row">
                    <input
                      type={showCred ? "text" : "password"}
                      className="key-input mono"
                      autoComplete="off"
                      placeholder="Paste credential…"
                      value={credentialDraft}
                      onChange={(e) => setCredentialDraft(e.target.value)}
                    />
                    <button
                      type="button"
                      className="row-action-btn"
                      aria-label={showCred ? "Hide credential" : "Show credential"}
                      onClick={() => setShowCred((prev) => !prev)}
                    >
                      {showCred ? <EyeOff size={14} aria-hidden="true" /> : <Eye size={14} aria-hidden="true" />}
                    </button>
                  </div>
                </label>
              )}

              <label className="field-group">
                <span>Permission Scopes (comma-separated)</span>
                <input
                  type="text"
                  className="mono"
                  value={scopesText}
                  onChange={(e) => setScopesText(e.target.value)}
                />
              </label>

              {(editingConn?.available_tools || selectedCatalogItem?.actions || []).some((a) => a.mutating) && (
                <div className="field-group">
                  <span>Approve Mutating / External Actions</span>
                  <div className="new-folder-box">
                    {(editingConn?.available_tools || selectedCatalogItem?.actions || [])
                      .filter((a) => a.mutating)
                      .map((act) => (
                        <label key={act.name} className="checkbox-inline">
                          <input
                            type="checkbox"
                            checked={approvedActions.includes(act.name)}
                            onChange={(e) =>
                              setApprovedActions((prev) =>
                                e.target.checked
                                  ? [...prev, act.name]
                                  : prev.filter((x) => x !== act.name)
                              )
                            }
                          />
                          <span className="mono">{act.name}</span>
                          <span className="muted-copy">— {act.description}</span>
                        </label>
                      ))}
                  </div>
                </div>
              )}

              <div className="modal-actions">
                <button type="button" className="ghost-btn" onClick={() => setModalOpen(null)}>
                  Cancel
                </button>
                <div className="modal-actions-right">
                  <button type="submit" className="primary-btn" disabled={busy}>
                    {busy ? "Saving…" : "Save Connector"}
                  </button>
                </div>
              </div>
            </form>
          </div>
        </div>
      )}
    </section>
  );
}
