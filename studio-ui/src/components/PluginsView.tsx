import { useEffect, useState } from "react";
import { AlertTriangle, Boxes, Check, Plus, Search, Shield, SlidersHorizontal, Trash2, Upload, X } from "lucide-react";
import {
  deletePluginApi,
  fetchPluginsCatalogApi,
  inspectPluginUploadApi,
  installPluginApi,
  updatePluginApi,
} from "../api";
import type { NoticeState, PluginCatalogItem, PluginInspectResult, PluginItem } from "../types";

type PluginsViewProps = {
  plugins: PluginItem[];
  onRefresh: () => Promise<void>;
  onNotice: (n: NoticeState) => void;
};

export function PluginsView({ plugins, onRefresh, onNotice }: PluginsViewProps) {
  const [tab, setTab] = useState<"installed" | "catalog">("installed");
  const [catalog, setCatalog] = useState<PluginCatalogItem[]>([]);
  const [search, setSearch] = useState("");
  const [confirmRemoveId, setConfirmRemoveId] = useState<string | null>(null);

  const [configuringPlugin, setConfiguringPlugin] = useState<PluginItem | null>(null);
  const [approvedPermsDraft, setApprovedPermsDraft] = useState<string[]>([]);
  const [trustedDraft, setTrustedDraft] = useState(false);
  const [configText, setConfigText] = useState("{}");

  const [importModalOpen, setImportModalOpen] = useState<"import" | "create" | null>(null);
  const [importPreview, setImportPreview] = useState<PluginInspectResult | null>(null);
  const [customName, setCustomName] = useState("");
  const [customVersion, setCustomVersion] = useState("1.0.0");
  const [customAuthor, setCustomAuthor] = useState("User");
  const [customDesc, setCustomDesc] = useState("");
  const [customPerms, setCustomPerms] = useState("filesystem:read");
  const [customTools, setCustomTools] = useState("custom.inspect");
  const [trustConfirmed, setTrustConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let active = true;
    fetchPluginsCatalogApi()
      .then((items) => {
        if (active) setCatalog(items);
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, []);

  const q = search.trim().toLowerCase();
  const installedSlugs = new Set(plugins.map((p) => p.slug));
  const visibleInstalled = plugins.filter(
    (p) => !q || p.name.toLowerCase().includes(q) || p.description.toLowerCase().includes(q)
  );
  const visibleCatalog = catalog.filter(
    (c) => !q || c.name.toLowerCase().includes(q) || c.description.toLowerCase().includes(q)
  );

  async function handleInstallCatalog(item: PluginCatalogItem) {
    const hasSensitive = item.sensitive_permissions.length > 0;
    try {
      await installPluginApi({
        slug: item.slug,
        name: item.name,
        version: item.version,
        author: item.author,
        description: item.description,
        required_permissions: item.required_permissions,
        approved_permissions: item.required_permissions.filter(
          (perm) => !item.sensitive_permissions.includes(perm)
        ),
        sensitive_permissions: item.sensitive_permissions,
        dependencies: item.dependencies,
        tools: item.tools,
        enabled: !hasSensitive,
        trusted: !hasSensitive,
        source: item.source,
      });
      await onRefresh();
      onNotice({
        tone: hasSensitive ? "info" : "success",
        text: hasSensitive
          ? `Installed "${item.name}". Review & approve its sensitive permissions before enabling.`
          : `Installed and enabled "${item.name}".`,
      });
    } catch (err) {
      onNotice({ tone: "error", text: err instanceof Error ? err.message : "Install failed." });
    }
  }

  async function handleInspectPluginFile(file: File | undefined) {
    if (!file) return;
    setBusy(true);
    try {
      const res = await inspectPluginUploadApi(file);
      setImportPreview(res);
      setTrustConfirmed(false);
    } catch (err) {
      onNotice({ tone: "error", text: err instanceof Error ? err.message : "Invalid plugin package." });
    } finally {
      setBusy(false);
    }
  }

  async function handleConfirmInstallModal(e: React.FormEvent) {
    e.preventDefault();
    if (busy) return;
    setBusy(true);
    try {
      if (importModalOpen === "import" && importPreview) {
        await installPluginApi({
          slug: importPreview.slug,
          name: importPreview.name,
          version: importPreview.version,
          author: importPreview.author,
          description: importPreview.description,
          required_permissions: importPreview.required_permissions,
          approved_permissions: trustConfirmed ? importPreview.required_permissions : [],
          sensitive_permissions: importPreview.sensitive_permissions,
          dependencies: importPreview.dependencies,
          tools: importPreview.tools,
          enabled: trustConfirmed,
          trusted: trustConfirmed,
          source: importPreview.source,
        });
        onNotice({ tone: "success", text: `Imported plugin "${importPreview.name}".` });
      } else if (importModalOpen === "create") {
        if (!customName.trim() || !customDesc.trim()) return;
        const perms = customPerms.split(",").map((p) => p.trim()).filter(Boolean);
        const tools = customTools
          .split(",")
          .map((t) => t.trim())
          .filter(Boolean)
          .map((t) => ({ name: t, description: t, permission: perms[0] || "plugin:run" }));
        const slug = customName.trim().toLowerCase().replace(/[^a-z0-9]+/g, "-");
        await installPluginApi({
          slug,
          name: customName.trim(),
          version: customVersion.trim() || "1.0.0",
          author: customAuthor.trim() || "User",
          description: customDesc.trim(),
          required_permissions: perms,
          approved_permissions: trustConfirmed ? perms : perms.filter((p) => p === "filesystem:read"),
          sensitive_permissions: perms.filter((p) =>
            ["filesystem:write", "shell:exec", "network:external", "credentials:access"].includes(p)
          ),
          dependencies: [],
          tools,
          enabled: true,
          trusted: trustConfirmed,
          source: "custom",
        });
        onNotice({ tone: "success", text: `Created plugin "${customName.trim()}".` });
      }
      await onRefresh();
      setImportModalOpen(null);
      setImportPreview(null);
    } catch (err) {
      onNotice({ tone: "error", text: err instanceof Error ? err.message : "Failed." });
    } finally {
      setBusy(false);
    }
  }

  async function handleSavePluginConfig(e: React.FormEvent) {
    e.preventDefault();
    if (!configuringPlugin || busy) return;
    let parsedCfg: Record<string, unknown> = {};
    try {
      parsedCfg = JSON.parse(configText || "{}");
    } catch {
      onNotice({ tone: "error", text: "Plugin configuration must be valid JSON." });
      return;
    }
    setBusy(true);
    try {
      await updatePluginApi(configuringPlugin.id, {
        approved_permissions: approvedPermsDraft,
        trusted: trustedDraft,
        config: parsedCfg,
      });
      await onRefresh();
      setConfiguringPlugin(null);
      onNotice({ tone: "success", text: `Saved permissions & config for ${configuringPlugin.name}.` });
    } catch (err) {
      onNotice({ tone: "error", text: err instanceof Error ? err.message : "Save failed." });
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="secondary-view" aria-labelledby="plugins-heading">
      <header className="view-header">
        <div>
          <h2 id="plugins-heading" className="view-title">
            Plugins &amp; Tool Capabilities
          </h2>
          <p className="view-subtitle">
            Extend QORVEX with modular tool packages. Sensitive permissions require explicit trust approval before AI agents can invoke them.
          </p>
        </div>
        <div className="provider-verify-actions">
          <button
            type="button"
            className="primary-btn"
            onClick={() => {
              setImportPreview(null);
              setTrustConfirmed(false);
              setImportModalOpen("create");
            }}
          >
            <Plus size={14} aria-hidden="true" />
            <span>Create Plugin</span>
          </button>
          <button
            type="button"
            className="secondary-btn"
            onClick={() => {
              setImportPreview(null);
              setTrustConfirmed(false);
              setImportModalOpen("import");
            }}
          >
            <Upload size={14} aria-hidden="true" />
            <span>Import Plugin</span>
          </button>
        </div>
      </header>

      <div className="panel-card">
        <div className="memory-filter-bar">
          <div className="settings-tabs" role="tablist">
            <button
              type="button"
              role="tab"
              aria-selected={tab === "installed"}
              className={`settings-tab ${tab === "installed" ? "active" : ""}`}
              onClick={() => setTab("installed")}
            >
              Installed ({plugins.length})
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={tab === "catalog"}
              className={`settings-tab ${tab === "catalog" ? "active" : ""}`}
              onClick={() => setTab("catalog")}
            >
              Plugin Catalog ({catalog.length})
            </button>
          </div>

          <div className="history-search-wrap memory-search-wrap">
            <Search size={13} className="history-search-icon" aria-hidden="true" />
            <input
              type="search"
              className="history-search-input"
              placeholder="Search plugins…"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
          </div>
        </div>

        {tab === "installed" ? (
          visibleInstalled.length === 0 ? (
            <p className="muted-copy">No plugins installed yet. QORVEX core remains functional without optional plugins.</p>
          ) : (
            <div className="stack-list">
              {visibleInstalled.map((plg) => (
                <div key={plg.id} className="stack-row memory-entry-row">
                  <div className="stack-row-info">
                    <div className="memory-badge-row">
                      <Boxes size={14} aria-hidden="true" />
                      <strong>{plg.name}</strong>
                      <span className="mono-badge">v{plg.version}</span>
                      <span className="mono-badge">{plg.author}</span>
                      {plg.sensitive_permissions.length > 0 && !plg.trusted && (
                        <span className="state-pill warning">NEEDS APPROVAL</span>
                      )}
                      <span className={`state-pill ${plg.enabled ? "ready" : "unconfigured"}`}>
                        {plg.enabled ? "ENABLED" : "DISABLED"}
                      </span>
                    </div>
                    <p className="muted-copy">{plg.description}</p>
                    <div className="memory-tags-row">
                      {plg.tools.map((t) => (
                        <span key={t.name} className="memory-tag-chip mono">
                          {t.name}
                        </span>
                      ))}
                    </div>
                  </div>
                  <div className="row-actions always">
                    <button
                      type="button"
                      className="secondary-btn compact"
                      onClick={() => {
                        if (plg.sensitive_permissions.length > 0 && !plg.trusted && !plg.enabled) {
                          setConfiguringPlugin(plg);
                          setApprovedPermsDraft(plg.approved_permissions);
                          setTrustedDraft(plg.trusted);
                          setConfigText(JSON.stringify(plg.config || {}, null, 2));
                          onNotice({
                            tone: "info",
                            text: "Review and approve sensitive permissions before enabling this plugin.",
                          });
                          return;
                        }
                        void updatePluginApi(plg.id, { enabled: !plg.enabled }).then(onRefresh);
                      }}
                    >
                      {plg.enabled ? "Disable" : "Enable"}
                    </button>
                    <button
                      type="button"
                      className="row-action-btn"
                      aria-label={`Configure ${plg.name}`}
                      onClick={() => {
                        setConfiguringPlugin(plg);
                        setApprovedPermsDraft(plg.approved_permissions);
                        setTrustedDraft(plg.trusted);
                        setConfigText(JSON.stringify(plg.config || {}, null, 2));
                      }}
                    >
                      <SlidersHorizontal size={13} aria-hidden="true" />
                    </button>
                    {confirmRemoveId === plg.id ? (
                      <div className="delete-confirm-actions">
                        <button
                          type="button"
                          className="inline-confirm-btn danger"
                          onClick={() =>
                            void deletePluginApi(plg.id).then(() => {
                              setConfirmRemoveId(null);
                              return onRefresh();
                            })
                          }
                        >
                          Uninstall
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
                        aria-label={`Uninstall ${plg.name}`}
                        onClick={() => setConfirmRemoveId(plg.id)}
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
            {visibleCatalog.map((item) => {
              const installed = installedSlugs.has(item.slug);
              return (
                <div key={item.slug} className="stack-row memory-entry-row">
                  <div className="stack-row-info">
                    <div className="memory-badge-row">
                      <strong>{item.name}</strong>
                      <span className="mono-badge">v{item.version}</span>
                      <span className="mono-badge">{item.author}</span>
                      {item.sensitive_permissions.length > 0 && (
                        <span className="state-pill warning">SENSITIVE PERMS</span>
                      )}
                    </div>
                    <p className="muted-copy">{item.description}</p>
                    <div className="memory-tags-row">
                      {item.required_permissions.map((perm) => (
                        <span key={perm} className="memory-tag-chip mono">
                          {perm}
                        </span>
                      ))}
                    </div>
                  </div>
                  <div className="row-actions always">
                    <button
                      type="button"
                      className={installed ? "secondary-btn compact" : "primary-btn compact"}
                      disabled={installed}
                      onClick={() => void handleInstallCatalog(item)}
                    >
                      {installed ? (
                        <>
                          <Check size={13} aria-hidden="true" />
                          <span>Installed</span>
                        </>
                      ) : (
                        <span>Install</span>
                      )}
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>

      {configuringPlugin && (
        <div
          className="modal-backdrop"
          role="dialog"
          aria-modal="true"
          onClick={(e) => {
            if (e.target === e.currentTarget) setConfiguringPlugin(null);
          }}
        >
          <div className="modal-card modal-card-wide">
            <div className="modal-header">
              <div className="modal-title-wrap">
                <Shield size={17} aria-hidden="true" />
                <h3 className="modal-title">
                  Configure {configuringPlugin.name} (v{configuringPlugin.version})
                </h3>
              </div>
              <button
                type="button"
                className="icon-btn"
                aria-label="Close config"
                onClick={() => setConfiguringPlugin(null)}
              >
                <X size={16} aria-hidden="true" />
              </button>
            </div>

            <form className="inline-form" onSubmit={(e) => void handleSavePluginConfig(e)}>
              <div className="field-group">
                <span>Required Permissions</span>
                <div className="new-folder-box">
                  {configuringPlugin.required_permissions.map((perm) => {
                    const isSens = configuringPlugin.sensitive_permissions.includes(perm);
                    return (
                      <label key={perm} className="checkbox-inline">
                        <input
                          type="checkbox"
                          checked={approvedPermsDraft.includes(perm)}
                          onChange={(e) =>
                            setApprovedPermsDraft((prev) =>
                              e.target.checked ? [...prev, perm] : prev.filter((p) => p !== perm)
                            )
                          }
                        />
                        <span className="mono">{perm}</span>
                        {isSens && <span className="state-pill warning">SENSITIVE</span>}
                      </label>
                    );
                  })}
                </div>
              </div>

              {configuringPlugin.sensitive_permissions.length > 0 && (
                <label className="checkbox-inline">
                  <input
                    type="checkbox"
                    checked={trustedDraft}
                    onChange={(e) => setTrustedDraft(e.target.checked)}
                  />
                  <span>Explicitly trust this plugin with approved sensitive permissions</span>
                </label>
              )}

              <label className="field-group">
                <span>Plugin Config (JSON)</span>
                <textarea
                  rows={4}
                  className="mono"
                  value={configText}
                  onChange={(e) => setConfigText(e.target.value)}
                />
              </label>

              <div className="modal-actions">
                <button
                  type="button"
                  className="ghost-btn"
                  onClick={() => setConfiguringPlugin(null)}
                >
                  Cancel
                </button>
                <div className="modal-actions-right">
                  <button type="submit" className="primary-btn" disabled={busy}>
                    Save Permissions &amp; Config
                  </button>
                </div>
              </div>
            </form>
          </div>
        </div>
      )}

      {importModalOpen && (
        <div
          className="modal-backdrop"
          role="dialog"
          aria-modal="true"
          onClick={(e) => {
            if (e.target === e.currentTarget) setImportModalOpen(null);
          }}
        >
          <div className="modal-card modal-card-wide">
            <div className="modal-header">
              <div className="modal-title-wrap">
                <Boxes size={17} aria-hidden="true" />
                <h3 className="modal-title">
                  {importModalOpen === "import" ? "Inspect & Import Plugin" : "Create Custom Plugin"}
                </h3>
              </div>
              <button
                type="button"
                className="icon-btn"
                aria-label="Close modal"
                onClick={() => setImportModalOpen(null)}
              >
                <X size={16} aria-hidden="true" />
              </button>
            </div>

            <form className="inline-form" onSubmit={(e) => void handleConfirmInstallModal(e)}>
              {importModalOpen === "import" ? (
                <>
                  <label className="field-group">
                    <span>Upload plugin.json or .zip plugin package</span>
                    <input
                      type="file"
                      accept=".json,.zip"
                      onChange={(e) => void handleInspectPluginFile(e.target.files?.[0])}
                    />
                  </label>
                  {importPreview && (
                    <div className="new-folder-box">
                      <div className="info-card-top">
                        <strong>
                          {importPreview.name} v{importPreview.version}
                        </strong>
                        <span className="mono-badge">Author: {importPreview.author}</span>
                      </div>
                      <p className="muted-copy">{importPreview.description}</p>
                      <div className="field-hint mono">
                        Permissions: {importPreview.required_permissions.join(", ") || "none"}
                      </div>
                      <div className="field-hint mono">
                        Dependencies: {importPreview.dependencies.join(", ") || "none"}
                      </div>
                      {importPreview.warning && (
                        <div className="scope-move-warning">
                          <AlertTriangle size={14} aria-hidden="true" />
                          <span>{importPreview.warning}</span>
                        </div>
                      )}
                      {importPreview.requires_trust_approval && (
                        <label className="checkbox-inline">
                          <input
                            type="checkbox"
                            checked={trustConfirmed}
                            onChange={(e) => setTrustConfirmed(e.target.checked)}
                          />
                          <span>I inspected this manifest and explicitly approve its permissions</span>
                        </label>
                      )}
                    </div>
                  )}
                </>
              ) : (
                <>
                  <div className="apply-path-grid">
                    <label className="field-group">
                      <span>Plugin Name</span>
                      <input
                        type="text"
                        required
                        value={customName}
                        onChange={(e) => setCustomName(e.target.value)}
                      />
                    </label>
                    <label className="field-group">
                      <span>Version / Author</span>
                      <div className="folder-picker-row">
                        <input
                          type="text"
                          value={customVersion}
                          onChange={(e) => setCustomVersion(e.target.value)}
                        />
                        <input
                          type="text"
                          value={customAuthor}
                          onChange={(e) => setCustomAuthor(e.target.value)}
                        />
                      </div>
                    </label>
                  </div>
                  <label className="field-group">
                    <span>Description</span>
                    <input
                      type="text"
                      required
                      value={customDesc}
                      onChange={(e) => setCustomDesc(e.target.value)}
                    />
                  </label>
                  <div className="apply-path-grid">
                    <label className="field-group">
                      <span>Required Permissions</span>
                      <input
                        type="text"
                        className="mono"
                        value={customPerms}
                        onChange={(e) => setCustomPerms(e.target.value)}
                      />
                    </label>
                    <label className="field-group">
                      <span>Exposed Tools</span>
                      <input
                        type="text"
                        className="mono"
                        value={customTools}
                        onChange={(e) => setCustomTools(e.target.value)}
                      />
                    </label>
                  </div>
                </>
              )}

              <div className="modal-actions">
                <button
                  type="button"
                  className="ghost-btn"
                  onClick={() => setImportModalOpen(null)}
                >
                  Cancel
                </button>
                <div className="modal-actions-right">
                  <button
                    type="submit"
                    className="primary-btn"
                    disabled={busy || (importModalOpen === "import" && !importPreview)}
                  >
                    {busy ? "Installing…" : "Install Plugin"}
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
