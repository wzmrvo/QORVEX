import { useRef, useState } from "react";
import {
  FileArchive,
  Folder,
  FolderCog,
  FolderOpen,
  FolderPlus,
  LayoutGrid,
  List,
  Pin,
  Search,
  Trash2,
  X,
} from "lucide-react";
import {
  createProjectApi,
  deleteProjectApi,
  importProjectZipApi,
  inspectProjectZipApi,
  inspectWorkspaceFolderApi,
  openProjectApi,
  pickNativeFolderApi,
  updateProjectApi,
} from "../api";
import type { FolderInspectResult, NoticeState, ProjectItem, ZipInspectResult } from "../types";

type ProjectsViewProps = {
  projects: ProjectItem[];
  activeProjectId: string | null;
  onOpenProject: (project: ProjectItem) => Promise<void>;
  onNewProject: () => void;
  onEditProject: (project: ProjectItem) => void;
  onRefresh: () => Promise<void>;
  onNotice: (n: NoticeState) => void;
};

type ProjectFilterTab = "recent" | "pinned" | "all";
type ProjectSortKey = "last_opened" | "name" | "updated_at";

export function ProjectsView({
  projects,
  activeProjectId,
  onOpenProject,
  onNewProject,
  onEditProject,
  onRefresh,
  onNotice,
}: ProjectsViewProps) {
  const [tab, setTab] = useState<ProjectFilterTab>("all");
  const [sortBy, setSortBy] = useState<ProjectSortKey>("last_opened");
  const [search, setSearch] = useState("");
  const [layout, setLayout] = useState<"list" | "grid">("list");
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);

  const [importOpen, setImportOpen] = useState<"folder" | "zip" | null>(null);
  const [folderPath, setFolderPath] = useState("");
  const [folderInspect, setFolderInspect] = useState<FolderInspectResult | null>(null);
  const [zipFile, setZipFile] = useState<File | null>(null);
  const [zipInspect, setZipInspect] = useState<ZipInspectResult | null>(null);
  const [importName, setImportName] = useState("");
  const [importDesc, setImportDesc] = useState("");
  const [importInstructions, setImportInstructions] = useState("");
  const [busyImport, setBusyImport] = useState(false);
  const zipInputRef = useRef<HTMLInputElement>(null);

  const q = search.trim().toLowerCase();
  const filtered = projects
    .filter((p) => {
      if (tab === "pinned" && !p.pinned) return false;
      if (!q) return true;
      return (
        p.name.toLowerCase().includes(q) ||
        (p.description || "").toLowerCase().includes(q) ||
        (p.workspace_path || "").toLowerCase().includes(q) ||
        (p.project_type || "").toLowerCase().includes(q)
      );
    })
    .slice()
    .sort((a, b) => {
      if (sortBy === "name") return a.name.localeCompare(b.name);
      if (sortBy === "updated_at") {
        return (b.updated_at || b.created_at).localeCompare(a.updated_at || a.created_at);
      }
      return (b.last_opened_at || b.created_at).localeCompare(a.last_opened_at || a.created_at);
    });

  const visibleProjects = tab === "recent" ? filtered.slice(0, 8) : filtered;

  async function handleTogglePin(proj: ProjectItem) {
    try {
      await updateProjectApi(proj.id, { pinned: !proj.pinned });
      await onRefresh();
    } catch (err) {
      onNotice({ tone: "error", text: err instanceof Error ? err.message : "Could not update pin." });
    }
  }

  async function handleDelete(proj: ProjectItem) {
    try {
      await deleteProjectApi(proj.id);
      setConfirmDeleteId(null);
      await onRefresh();
      onNotice({ tone: "info", text: `Deleted project "${proj.name}".` });
    } catch (err) {
      onNotice({ tone: "error", text: err instanceof Error ? err.message : "Delete failed." });
    }
  }

  async function handlePickAndInspectFolder() {
    setBusyImport(true);
    try {
      const picked = await pickNativeFolderApi();
      if (!picked.cancelled && picked.path) {
        setFolderPath(picked.path);
        const info = await inspectWorkspaceFolderApi(picked.path);
        setFolderInspect(info);
        if (!importName.trim()) setImportName(info.suggested_name);
      }
    } catch (err) {
      onNotice({ tone: "error", text: err instanceof Error ? err.message : "Could not open folder." });
    } finally {
      setBusyImport(false);
    }
  }

  async function handleInspectFolderPath() {
    if (!folderPath.trim()) return;
    setBusyImport(true);
    try {
      const info = await inspectWorkspaceFolderApi(folderPath.trim());
      setFolderInspect(info);
      if (!importName.trim()) setImportName(info.suggested_name);
    } catch (err) {
      onNotice({ tone: "error", text: err instanceof Error ? err.message : "Could not inspect folder." });
    } finally {
      setBusyImport(false);
    }
  }

  async function handleSelectZipFile(file: File | undefined) {
    if (!file) return;
    setBusyImport(true);
    try {
      const inspected = await inspectProjectZipApi(file);
      setZipFile(file);
      setZipInspect(inspected);
      if (!importName.trim()) setImportName(file.name.replace(/\.zip$/i, ""));
    } catch (err) {
      onNotice({ tone: "error", text: err instanceof Error ? err.message : "Invalid ZIP archive." });
    } finally {
      setBusyImport(false);
    }
  }

  async function handleConfirmImport() {
    if (!importName.trim() || busyImport) return;
    setBusyImport(true);
    try {
      if (importOpen === "folder") {
        const created = await createProjectApi(
          importName.trim(),
          importDesc.trim() || `Imported local folder (${folderInspect?.project_type || "general"})`,
          folderPath.trim(),
          importInstructions.trim(),
          "imported_folder"
        );
        await openProjectApi(created.id);
        await onRefresh();
        await onOpenProject(created);
        onNotice({ tone: "success", text: `Imported project "${created.name}".` });
      } else if (importOpen === "zip" && zipFile) {
        const res = await importProjectZipApi(
          zipFile,
          importName.trim(),
          importDesc.trim(),
          importInstructions.trim()
        );
        await onRefresh();
        await onOpenProject(res.project);
        onNotice({
          tone: "success",
          text: `Extracted ${res.import_report.file_count} files into "${res.project.name}".`,
        });
      }
      setImportOpen(null);
      setFolderInspect(null);
      setZipInspect(null);
      setZipFile(null);
      setImportName("");
      setImportDesc("");
      setImportInstructions("");
    } catch (err) {
      onNotice({ tone: "error", text: err instanceof Error ? err.message : "Import failed." });
    } finally {
      setBusyImport(false);
    }
  }

  return (
    <section className="secondary-view" aria-labelledby="projects-heading">
      <header className="view-header">
        <div>
          <h2 id="projects-heading" className="view-title">
            Projects &amp; Workspaces
          </h2>
          <p className="view-subtitle">
            Open an existing project folder, import a clean ZIP archive, or create a blank or templated workspace.
          </p>
        </div>
        <div className="provider-verify-actions">
          <button type="button" className="primary-btn" onClick={onNewProject}>
            <FolderPlus size={14} aria-hidden="true" />
            <span>New Project</span>
          </button>
          <button
            type="button"
            className="secondary-btn"
            onClick={() => {
              setImportOpen("folder");
              setFolderInspect(null);
            }}
          >
            <FolderOpen size={14} aria-hidden="true" />
            <span>Open Local Folder</span>
          </button>
          <button
            type="button"
            className="secondary-btn"
            onClick={() => {
              setImportOpen("zip");
              setZipInspect(null);
              setZipFile(null);
            }}
          >
            <FileArchive size={14} aria-hidden="true" />
            <span>Import ZIP</span>
          </button>
        </div>
      </header>

      <div className="panel-card">
        <div className="memory-filter-bar">
          <div className="settings-tabs" role="tablist" aria-label="Project views">
            {(
              [
                ["all", `All (${projects.length})`],
                ["recent", "Recent"],
                ["pinned", `Pinned (${projects.filter((p) => p.pinned).length})`],
              ] as const
            ).map(([key, label]) => (
              <button
                key={key}
                type="button"
                role="tab"
                aria-selected={tab === key}
                className={`settings-tab ${tab === key ? "active" : ""}`}
                onClick={() => setTab(key)}
              >
                {label}
              </button>
            ))}
          </div>

          <div className="project-toolbar-right">
            <div className="history-search-wrap memory-search-wrap">
              <Search size={13} className="history-search-icon" aria-hidden="true" />
              <input
                type="search"
                className="history-search-input"
                placeholder="Search projects…"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
              />
            </div>

            <select
              aria-label="Sort projects"
              className="dark-select"
              value={sortBy}
              onChange={(e) => setSortBy(e.target.value as ProjectSortKey)}
            >
              <option value="last_opened">Recently Opened</option>
              <option value="name">Name (A–Z)</option>
              <option value="updated_at">Date Modified</option>
            </select>

            <div className="memory-preview-toggle">
              <button
                type="button"
                className={`mini-tab-btn ${layout === "list" ? "active" : ""}`}
                aria-label="List view"
                onClick={() => setLayout("list")}
              >
                <List size={13} aria-hidden="true" />
              </button>
              <button
                type="button"
                className={`mini-tab-btn ${layout === "grid" ? "active" : ""}`}
                aria-label="Grid view"
                onClick={() => setLayout("grid")}
              >
                <LayoutGrid size={13} aria-hidden="true" />
              </button>
            </div>
          </div>
        </div>

        {visibleProjects.length === 0 ? (
          <p className="muted-copy">
            No matching projects yet. Create a project or open a local folder to begin.
          </p>
        ) : (
          <div className={layout === "grid" ? "projects-grid" : "stack-list"}>
            {visibleProjects.map((proj) => {
              const isSelected = proj.id === activeProjectId;
              const openedLabel = proj.last_opened_at
                ? new Date(proj.last_opened_at).toLocaleDateString()
                : new Date(proj.created_at).toLocaleDateString();
              return (
                <div
                  key={proj.id}
                  className={`stack-row project-entry-row ${isSelected ? "selected" : ""}`}
                >
                  <button
                    type="button"
                    className="stack-row-btn"
                    onClick={() => void onOpenProject(proj)}
                  >
                    <div className="project-row-head">
                      <Folder size={15} aria-hidden="true" />
                      <strong>{proj.name}</strong>
                      {proj.project_type && proj.project_type !== "general" && (
                        <span className="mono-badge">{proj.project_type}</span>
                      )}
                      {isSelected && <span className="state-pill ready">ACTIVE</span>}
                    </div>
                    {proj.description && <p className="muted-copy">{proj.description}</p>}
                    <div className="project-row-meta mono">
                      <span>{proj.workspace_path || "No linked folder"}</span>
                      <span>Opened {openedLabel}</span>
                    </div>
                  </button>

                  <div className="row-actions always">
                    <button
                      type="button"
                      className={`row-action-btn ${proj.pinned ? "confirm" : ""}`}
                      aria-label={proj.pinned ? `Unpin ${proj.name}` : `Pin ${proj.name}`}
                      title={proj.pinned ? "Unpin" : "Pin project"}
                      onClick={() => void handleTogglePin(proj)}
                    >
                      <Pin size={13} aria-hidden="true" />
                    </button>
                    <button
                      type="button"
                      className="row-action-btn"
                      aria-label={`Project settings for ${proj.name}`}
                      title="Project settings"
                      onClick={() => onEditProject(proj)}
                    >
                      <FolderCog size={13} aria-hidden="true" />
                    </button>
                    {confirmDeleteId === proj.id ? (
                      <div className="delete-confirm-actions">
                        <button
                          type="button"
                          className="inline-confirm-btn danger"
                          onClick={() => void handleDelete(proj)}
                        >
                          Delete
                        </button>
                        <button
                          type="button"
                          className="inline-confirm-btn"
                          onClick={() => setConfirmDeleteId(null)}
                        >
                          Cancel
                        </button>
                      </div>
                    ) : (
                      <button
                        type="button"
                        className="row-action-btn danger"
                        aria-label={`Delete ${proj.name}`}
                        onClick={() => setConfirmDeleteId(proj.id)}
                      >
                        <Trash2 size={13} aria-hidden="true" />
                      </button>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>

      {importOpen && (
        <div
          className="modal-backdrop"
          role="dialog"
          aria-modal="true"
          onClick={(e) => {
            if (e.target === e.currentTarget) setImportOpen(null);
          }}
        >
          <div className="modal-card modal-card-wide">
            <div className="modal-header">
              <div className="modal-title-wrap">
                {importOpen === "zip" ? (
                  <FileArchive size={17} aria-hidden="true" />
                ) : (
                  <FolderOpen size={17} aria-hidden="true" />
                )}
                <h3 className="modal-title">
                  {importOpen === "zip" ? "Import Project from ZIP" : "Open & Inspect Local Folder"}
                </h3>
              </div>
              <button
                type="button"
                className="icon-btn"
                aria-label="Close import modal"
                onClick={() => setImportOpen(null)}
              >
                <X size={16} aria-hidden="true" />
              </button>
            </div>

            <div className="inline-form">
              {importOpen === "folder" ? (
                <div className="field-group">
                  <span>Local Folder Path</span>
                  <div className="folder-picker-row">
                    <input
                      type="text"
                      className="mono"
                      placeholder="C:\Users\...\my-project"
                      value={folderPath}
                      onChange={(e) => setFolderPath(e.target.value)}
                    />
                    <button
                      type="button"
                      className="secondary-btn compact"
                      disabled={busyImport}
                      onClick={() => void handlePickAndInspectFolder()}
                    >
                      Browse…
                    </button>
                    <button
                      type="button"
                      className="secondary-btn compact"
                      disabled={busyImport || !folderPath.trim()}
                      onClick={() => void handleInspectFolderPath()}
                    >
                      Inspect
                    </button>
                  </div>
                </div>
              ) : (
                <div className="field-group">
                  <span>Project Archive (.zip)</span>
                  <input
                    ref={zipInputRef}
                    type="file"
                    accept=".zip"
                    onChange={(e) => void handleSelectZipFile(e.target.files?.[0])}
                  />
                  <span className="field-hint">
                    Inspects structure before extracting; excludes node_modules, .git, .venv, and .env files.
                  </span>
                </div>
              )}

              {(folderInspect || zipInspect) && (
                <div className="new-folder-box">
                  <div className="info-card-top">
                    <strong>
                      Detected type: {(folderInspect || zipInspect)?.project_type}
                    </strong>
                    <span className="mono-badge">
                      {(folderInspect || zipInspect)?.file_count} files
                    </span>
                  </div>
                  {(folderInspect || zipInspect)?.config_files.length ? (
                    <div className="field-hint mono">
                      Configs: {(folderInspect || zipInspect)?.config_files.join(", ")}
                    </div>
                  ) : null}
                  {folderInspect?.skipped_dirs.length ? (
                    <div className="field-hint">
                      Skipped noisy directories: {folderInspect.skipped_dirs.join(", ")}
                    </div>
                  ) : null}
                  {zipInspect?.skipped_items.length ? (
                    <div className="field-hint">
                      Skipped build/cache/secret entries: {zipInspect.skipped_items.length}
                    </div>
                  ) : null}
                </div>
              )}

              <label className="field-group">
                <span>Project Name</span>
                <input
                  type="text"
                  placeholder="Project display name"
                  value={importName}
                  onChange={(e) => setImportName(e.target.value)}
                />
              </label>

              <label className="field-group">
                <span>Description (Optional)</span>
                <input
                  type="text"
                  placeholder="Short project summary…"
                  value={importDesc}
                  onChange={(e) => setImportDesc(e.target.value)}
                />
              </label>

              <label className="field-group">
                <span>Project AI Instructions (Optional)</span>
                <textarea
                  rows={2}
                  placeholder="Rules all AI providers must follow inside this project…"
                  value={importInstructions}
                  onChange={(e) => setImportInstructions(e.target.value)}
                />
              </label>

              <div className="modal-actions">
                <button type="button" className="ghost-btn" onClick={() => setImportOpen(null)}>
                  Cancel
                </button>
                <div className="modal-actions-right">
                  <button
                    type="button"
                    className="primary-btn"
                    disabled={
                      busyImport ||
                      !importName.trim() ||
                      (importOpen === "folder" && !folderPath.trim()) ||
                      (importOpen === "zip" && !zipFile)
                    }
                    onClick={() => void handleConfirmImport()}
                  >
                    {busyImport ? "Importing…" : "Import & Open Project"}
                  </button>
                </div>
              </div>
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
