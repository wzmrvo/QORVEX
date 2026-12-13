import { useEffect, useState } from "react";
import { AlertTriangle, Check, FolderOpen, Pencil, Plus, Search, Trash2, Upload, Wand2, X } from "lucide-react";
import {
  createSkillApi,
  deleteSkillApi,
  fetchSkillsCatalogApi,
  inspectSkillFolderApi,
  inspectSkillUploadApi,
  updateSkillApi,
} from "../api";
import type { NoticeState, ProjectItem, SkillCatalogItem, SkillInspectResult, SkillItem } from "../types";

type SkillsViewProps = {
  skills: SkillItem[];
  projects: ProjectItem[];
  activeProjectId: string | null;
  onRefresh: () => Promise<void>;
  onNotice: (n: NoticeState) => void;
};

type SkillTab = "installed" | "catalog";

export function SkillsView({
  skills,
  projects,
  activeProjectId,
  onRefresh,
  onNotice,
}: SkillsViewProps) {
  const [tab, setTab] = useState<SkillTab>("installed");
  const [catalog, setCatalog] = useState<SkillCatalogItem[]>([]);
  const [search, setSearch] = useState("");
  const [scopeFilter, setScopeFilter] = useState<"all" | "global" | "project">("all");
  const [confirmRemoveId, setConfirmRemoveId] = useState<string | null>(null);

  const [modalOpen, setModalOpen] = useState<"create" | "edit" | "import" | null>(null);
  const [editingSkill, setEditingSkill] = useState<SkillItem | null>(null);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [instructions, setInstructions] = useState("");
  const [tasksText, setTasksText] = useState("");
  const [toolsText, setToolsText] = useState("");
  const [scope, setScope] = useState<"global" | "project">("global");
  const [projectId, setProjectId] = useState<string>(activeProjectId || "");
  const [agents, setAgents] = useState<string[]>(["openai", "anthropic", "gemini", "freellmapi"]);

  const [importPreview, setImportPreview] = useState<SkillInspectResult | null>(null);
  const [importFolderPath, setImportFolderPath] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let active = true;
    fetchSkillsCatalogApi()
      .then((items) => {
        if (active) setCatalog(items);
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, []);

  const projectNames = new Map(projects.map((p) => [p.id, p.name]));
  const installedSlugs = new Set(skills.map((s) => s.slug));
  const q = search.trim().toLowerCase();

  const visibleInstalled = skills.filter((s) => {
    if (scopeFilter !== "all" && s.scope !== scopeFilter) return false;
    if (!q) return true;
    return (
      s.name.toLowerCase().includes(q) ||
      s.description.toLowerCase().includes(q) ||
      s.supported_tasks.join(" ").toLowerCase().includes(q)
    );
  });

  const visibleCatalog = catalog.filter((c) => {
    if (!q) return true;
    return (
      c.name.toLowerCase().includes(q) ||
      c.description.toLowerCase().includes(q) ||
      c.supported_tasks.join(" ").toLowerCase().includes(q)
    );
  });

  function openCreateModal() {
    setEditingSkill(null);
    setName("");
    setDescription("");
    setInstructions("");
    setTasksText("");
    setToolsText("");
    setScope(activeProjectId ? "project" : "global");
    setProjectId(activeProjectId || projects[0]?.id || "");
    setAgents(["openai", "anthropic", "gemini", "freellmapi"]);
    setImportPreview(null);
    setModalOpen("create");
  }

  function openEditModal(skl: SkillItem) {
    setEditingSkill(skl);
    setName(skl.name);
    setDescription(skl.description);
    setInstructions(skl.instructions);
    setTasksText(skl.supported_tasks.join(", "));
    setToolsText(skl.required_tools.join(", "));
    setScope(skl.scope);
    setProjectId(skl.project_id || projects[0]?.id || "");
    setAgents(skl.applicable_agents.length ? skl.applicable_agents : ["openai", "anthropic", "gemini", "freellmapi"]);
    setImportPreview(null);
    setModalOpen("edit");
  }

  async function handleSaveSkill(e: React.FormEvent) {
    e.preventDefault();
    if (!name.trim() || !instructions.trim() || busy) return;
    setBusy(true);
    const parsedTasks = tasksText.split(",").map((t) => t.trim()).filter(Boolean);
    const parsedTools = toolsText.split(",").map((t) => t.trim()).filter(Boolean);

    try {
      if (editingSkill) {
        await updateSkillApi(editingSkill.id, {
          name: name.trim(),
          description: description.trim(),
          instructions: instructions.trim(),
          supported_tasks: parsedTasks,
          required_tools: parsedTools,
          applicable_agents: agents,
          scope,
          project_id: scope === "project" ? projectId : null,
        });
        onNotice({ tone: "success", text: `Updated skill "${name.trim()}".` });
      } else {
        await createSkillApi({
          slug: importPreview?.slug,
          name: name.trim(),
          description: description.trim(),
          instructions: instructions.trim(),
          supported_tasks: parsedTasks,
          required_tools: parsedTools,
          applicable_agents: agents,
          scope,
          project_id: scope === "project" ? projectId : null,
          source: importPreview?.source || "custom",
          scripts_detected: Boolean(importPreview?.scripts_detected),
        });
        onNotice({ tone: "success", text: `Skill "${name.trim()}" is now active.` });
      }
      await onRefresh();
      setModalOpen(null);
    } catch (err) {
      onNotice({ tone: "error", text: err instanceof Error ? err.message : "Could not save skill." });
    } finally {
      setBusy(false);
    }
  }

  async function handleInstallCatalogItem(item: SkillCatalogItem) {
    try {
      await createSkillApi({
        slug: item.slug,
        name: item.name,
        description: item.description,
        instructions: item.instructions,
        supported_tasks: item.supported_tasks,
        required_tools: item.required_tools,
        applicable_agents: item.applicable_agents,
        scope: "global",
        source: item.source,
        scripts_detected: item.scripts_detected,
      });
      await onRefresh();
      onNotice({ tone: "success", text: `Installed skill "${item.name}".` });
    } catch (err) {
      onNotice({ tone: "error", text: err instanceof Error ? err.message : "Install failed." });
    }
  }

  async function handleInspectSkillFile(file: File | undefined) {
    if (!file) return;
    setBusy(true);
    try {
      const res = await inspectSkillUploadApi(file);
      setImportPreview(res);
      setName(res.name);
      setDescription(res.description);
      setInstructions(res.instructions);
      setTasksText(res.supported_tasks.join(", "));
      setToolsText(res.required_tools.join(", "));
    } catch (err) {
      onNotice({ tone: "error", text: err instanceof Error ? err.message : "Inspection failed." });
    } finally {
      setBusy(false);
    }
  }

  async function handleInspectSkillFolder() {
    if (!importFolderPath.trim()) return;
    setBusy(true);
    try {
      const res = await inspectSkillFolderApi(importFolderPath.trim());
      setImportPreview(res);
      setName(res.name);
      setDescription(res.description);
      setInstructions(res.instructions);
      setTasksText(res.supported_tasks.join(", "));
      setToolsText(res.required_tools.join(", "));
    } catch (err) {
      onNotice({ tone: "error", text: err instanceof Error ? err.message : "Folder inspection failed." });
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="secondary-view" aria-labelledby="skills-heading">
      <header className="view-header">
        <div>
          <h2 id="skills-heading" className="view-title">
            Skills &amp; Agent Workflows
          </h2>
          <p className="view-subtitle">
            Install reusable SKILL.md packages or custom workflows. Relevant enabled skills are retrieved automatically per task without bloating unrelated chats.
          </p>
        </div>
        <div className="provider-verify-actions">
          <button type="button" className="primary-btn" onClick={openCreateModal}>
            <Plus size={14} aria-hidden="true" />
            <span>Create Skill</span>
          </button>
          <button
            type="button"
            className="secondary-btn"
            onClick={() => {
              setEditingSkill(null);
              setImportPreview(null);
              setName("");
              setDescription("");
              setInstructions("");
              setModalOpen("import");
            }}
          >
            <Upload size={14} aria-hidden="true" />
            <span>Import Skill</span>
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
              Installed ({skills.length})
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={tab === "catalog"}
              className={`settings-tab ${tab === "catalog" ? "active" : ""}`}
              onClick={() => setTab("catalog")}
            >
              Available Catalog ({catalog.length})
            </button>
          </div>

          <div className="project-toolbar-right">
            {tab === "installed" && (
              <select
                aria-label="Filter skills by scope"
                className="dark-select"
                value={scopeFilter}
                onChange={(e) => setScopeFilter(e.target.value as "all" | "global" | "project")}
              >
                <option value="all">All Scopes</option>
                <option value="global">Global</option>
                <option value="project">Project-Specific</option>
              </select>
            )}
            <div className="history-search-wrap memory-search-wrap">
              <Search size={13} className="history-search-icon" aria-hidden="true" />
              <input
                type="search"
                className="history-search-input"
                placeholder="Search skills…"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
              />
            </div>
          </div>
        </div>

        {tab === "installed" ? (
          visibleInstalled.length === 0 ? (
            <p className="muted-copy">
              No installed skills match. Install from Available Catalog or create a custom skill.
            </p>
          ) : (
            <div className="stack-list">
              {visibleInstalled.map((skl) => (
                <div key={skl.id} className="stack-row memory-entry-row">
                  <div className="stack-row-info">
                    <div className="memory-badge-row">
                      <Wand2 size={14} aria-hidden="true" />
                      <strong>{skl.name}</strong>
                      <span className="mono-badge">
                        {skl.scope === "global"
                          ? "Global"
                          : `Project: ${projectNames.get(skl.project_id || "") || "Scoped"}`}
                      </span>
                      <span className="mono-badge">{skl.source}</span>
                      {skl.scripts_detected && (
                        <span className="state-pill warning">SCRIPTS NON-EXEC</span>
                      )}
                      <span className={`state-pill ${skl.enabled ? "ready" : "unconfigured"}`}>
                        {skl.enabled ? "ENABLED" : "DISABLED"}
                      </span>
                    </div>
                    <p className="muted-copy">{skl.description}</p>
                    {skl.supported_tasks.length > 0 && (
                      <div className="memory-tags-row">
                        {skl.supported_tasks.map((t) => (
                          <span key={t} className="memory-tag-chip">
                            {t}
                          </span>
                        ))}
                      </div>
                    )}
                  </div>

                  <div className="row-actions always">
                    <button
                      type="button"
                      className="secondary-btn compact"
                      onClick={() =>
                        void updateSkillApi(skl.id, { enabled: !skl.enabled }).then(onRefresh)
                      }
                    >
                      {skl.enabled ? "Disable" : "Enable"}
                    </button>
                    <button
                      type="button"
                      className="row-action-btn"
                      aria-label={`Edit ${skl.name}`}
                      onClick={() => openEditModal(skl)}
                    >
                      <Pencil size={13} aria-hidden="true" />
                    </button>
                    {confirmRemoveId === skl.id ? (
                      <div className="delete-confirm-actions">
                        <button
                          type="button"
                          className="inline-confirm-btn danger"
                          onClick={() =>
                            void deleteSkillApi(skl.id).then(() => {
                              setConfirmRemoveId(null);
                              return onRefresh();
                            })
                          }
                        >
                          Remove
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
                        aria-label={`Remove ${skl.name}`}
                        onClick={() => setConfirmRemoveId(skl.id)}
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
              const alreadyInstalled = installedSlugs.has(item.slug);
              return (
                <div key={item.slug} className="stack-row memory-entry-row">
                  <div className="stack-row-info">
                    <div className="memory-badge-row">
                      <strong>{item.name}</strong>
                      <span className="mono-badge">
                        {item.source === "agents_repo" ? ".agents/skills" : "Official Skill"}
                      </span>
                      {item.scripts_detected && (
                        <span className="state-pill warning">INSTRUCTIONS ONLY</span>
                      )}
                    </div>
                    <p className="muted-copy">{item.description}</p>
                  </div>
                  <div className="row-actions always">
                    <button
                      type="button"
                      className={alreadyInstalled ? "secondary-btn compact" : "primary-btn compact"}
                      disabled={alreadyInstalled}
                      onClick={() => void handleInstallCatalogItem(item)}
                    >
                      {alreadyInstalled ? (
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
                <Wand2 size={17} aria-hidden="true" />
                <h3 className="modal-title">
                  {modalOpen === "edit"
                    ? "Edit Skill"
                    : modalOpen === "import"
                      ? "Import Skill Package"
                      : "Create Custom Skill"}
                </h3>
              </div>
              <button
                type="button"
                className="icon-btn"
                aria-label="Close skill modal"
                onClick={() => setModalOpen(null)}
              >
                <X size={16} aria-hidden="true" />
              </button>
            </div>

            {modalOpen === "import" && (
              <div className="new-folder-box">
                <label className="field-group">
                  <span>Upload SKILL.md, Markdown, or ZIP skill archive</span>
                  <input
                    type="file"
                    accept=".md,.markdown,.txt,.zip"
                    onChange={(e) => void handleInspectSkillFile(e.target.files?.[0])}
                  />
                </label>
                <div className="folder-picker-row">
                  <input
                    type="text"
                    className="mono"
                    placeholder="Or inspect local skill folder path…"
                    value={importFolderPath}
                    onChange={(e) => setImportFolderPath(e.target.value)}
                  />
                  <button
                    type="button"
                    className="secondary-btn compact"
                    disabled={busy || !importFolderPath.trim()}
                    onClick={() => void handleInspectSkillFolder()}
                  >
                    <FolderOpen size={13} aria-hidden="true" />
                    <span>Inspect Folder</span>
                  </button>
                </div>
                {importPreview?.warning && (
                  <div className="scope-move-warning">
                    <AlertTriangle size={14} aria-hidden="true" />
                    <span>{importPreview.warning}</span>
                  </div>
                )}
              </div>
            )}

            <form className="inline-form" onSubmit={(e) => void handleSaveSkill(e)}>
              <div className="apply-path-grid">
                <label className="field-group">
                  <span>Skill Name</span>
                  <input
                    type="text"
                    required
                    value={name}
                    placeholder="e.g. Database Audit Workflow"
                    onChange={(e) => setName(e.target.value)}
                  />
                </label>
                <label className="field-group">
                  <span>Scope</span>
                  <select
                    value={scope}
                    onChange={(e) => setScope(e.target.value as "global" | "project")}
                  >
                    <option value="global">Global (all projects)</option>
                    <option value="project">Project-Specific</option>
                  </select>
                </label>
              </div>

              {scope === "project" && (
                <label className="field-group">
                  <span>Assigned Project</span>
                  <select
                    value={projectId}
                    required
                    onChange={(e) => setProjectId(e.target.value)}
                  >
                    <option value="">Select project…</option>
                    {projects.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.name}
                      </option>
                    ))}
                  </select>
                </label>
              )}

              <label className="field-group">
                <span>Description</span>
                <input
                  type="text"
                  value={description}
                  placeholder="When and why QORVEX should retrieve this skill…"
                  onChange={(e) => setDescription(e.target.value)}
                />
              </label>

              <label className="field-group">
                <span>Instructions (Markdown)</span>
                <textarea
                  rows={5}
                  required
                  value={instructions}
                  placeholder="Step-by-step guidance treated strictly as agent instructions…"
                  onChange={(e) => setInstructions(e.target.value)}
                />
              </label>

              <div className="apply-path-grid">
                <label className="field-group">
                  <span>Supported Tasks (comma-separated)</span>
                  <input
                    type="text"
                    value={tasksText}
                    placeholder="sql, schema, migration"
                    onChange={(e) => setTasksText(e.target.value)}
                  />
                </label>
                <label className="field-group">
                  <span>Required Tools (comma-separated)</span>
                  <input
                    type="text"
                    value={toolsText}
                    placeholder="workspace.read, database.inspect"
                    onChange={(e) => setToolsText(e.target.value)}
                  />
                </label>
              </div>

              <div className="field-group">
                <span>Applicable AI Providers</span>
                <div className="memory-tags-row">
                  {(["openai", "anthropic", "gemini", "freellmapi"] as const).map((pid) => (
                    <label key={pid} className="checkbox-inline">
                      <input
                        type="checkbox"
                        checked={agents.includes(pid)}
                        onChange={(e) =>
                          setAgents((prev) =>
                            e.target.checked ? [...prev, pid] : prev.filter((x) => x !== pid)
                          )
                        }
                      />
                      <span>{pid}</span>
                    </label>
                  ))}
                </div>
              </div>

              <div className="modal-actions">
                <button type="button" className="ghost-btn" onClick={() => setModalOpen(null)}>
                  Cancel
                </button>
                <div className="modal-actions-right">
                  <button type="submit" className="primary-btn" disabled={busy}>
                    {busy ? "Saving…" : editingSkill ? "Save Changes" : "Install Skill"}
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
