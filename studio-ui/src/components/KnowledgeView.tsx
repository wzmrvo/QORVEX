import { useState } from "react";
import {
  BookmarkPlus,
  Check,
  FolderCog,
  FolderPlus,
  Pencil,
  Search,
  Trash2,
  X,
} from "lucide-react";
import {
  deleteMemoryApi,
  deleteProjectApi,
  fetchVaultNoteDetail,
  saveProjectKnowledgeApi,
  updateMemoryApi,
} from "../api";
import type {
  MemoryItem,
  NoticeState,
  ProjectItem,
  VaultNoteDetail,
  VaultNoteSummary,
} from "../types";
import { AddMemoryModal } from "./AddMemoryModal";
import { MarkdownMessage } from "./MarkdownMessage";

type KnowledgeViewProps = {
  projects: ProjectItem[];
  memories: MemoryItem[];
  vaultNotes: VaultNoteSummary[];
  activeProjectId: string | null;
  onNewProject: () => void;
  onEditProject: (project: ProjectItem) => void;
  onSelectProject: (projectId: string | null) => void;
  onRefresh: () => Promise<void>;
  onNotice: (n: NoticeState) => void;
};

type LocationFilter = "all" | "global" | "shared" | "project";

export function KnowledgeView({
  projects,
  memories,
  vaultNotes,
  activeProjectId,
  onNewProject,
  onEditProject,
  onSelectProject,
  onRefresh,
  onNotice,
}: KnowledgeViewProps) {
  const [memSearch, setMemSearch] = useState("");
  const [locationFilter, setLocationFilter] = useState<LocationFilter>("all");
  const [projectFilterId, setProjectFilterId] = useState<string>(activeProjectId || "all");

  const [memoryModalOpen, setMemoryModalOpen] = useState(false);
  const [editingMemory, setEditingMemory] = useState<MemoryItem | null>(null);

  const [confirmDeleteProjId, setConfirmDeleteProjId] = useState<string | null>(null);
  const [confirmDeleteMemId, setConfirmDeleteMemId] = useState<string | null>(null);

  const [noteTitle, setNoteTitle] = useState("");
  const [noteContent, setNoteContent] = useState("");
  const [selectedNote, setSelectedNote] = useState<VaultNoteDetail | null>(null);

  const activeProject = projects.find((p) => p.id === activeProjectId) || null;
  const projectNameById = new Map(projects.map((p) => [p.id, p.name]));

  const q = memSearch.trim().toLowerCase();
  const visibleMemories = memories.filter((m) => {
    const isProjectScope = m.scope === "project" || m.scope === "procedure" || m.scope === "decision";
    if (locationFilter === "global" && m.scope !== "global") return false;
    if (locationFilter === "shared" && m.scope !== "shared") return false;
    if (locationFilter === "project") {
      if (!isProjectScope) return false;
      if (projectFilterId !== "all" && m.project_id !== projectFilterId) return false;
    } else if (locationFilter === "all" && projectFilterId !== "all" && isProjectScope) {
      if (m.project_id !== projectFilterId) return false;
    }

    if (!q) return true;
    const projName = (m.project_id ? projectNameById.get(m.project_id) || "" : "").toLowerCase();
    const tagsJoined = (m.tags || []).join(" ").toLowerCase();
    return (
      m.title.toLowerCase().includes(q) ||
      m.content.toLowerCase().includes(q) ||
      (m.category || "").toLowerCase().includes(q) ||
      tagsJoined.includes(q) ||
      projName.includes(q)
    );
  });

  const visibleVaultNotes = vaultNotes.filter((n) => {
    const fmPid = typeof n.frontmatter?.project_id === "string" ? n.frontmatter.project_id : null;
    if (fmPid && fmPid !== activeProjectId) return false;
    if (!q) return true;
    return (
      n.title.toLowerCase().includes(q) ||
      n.folder.toLowerCase().includes(q) ||
      n.tags.some((t) => t.toLowerCase().includes(q))
    );
  });

  async function handleMemoryStatus(id: string, status: "approved" | "rejected") {
    try {
      await updateMemoryApi(id, { status });
      await onRefresh();
      onNotice({
        tone: "success",
        text:
          status === "approved"
            ? "Memory approved and synced to Obsidian."
            : "Memory rejected.",
      });
    } catch (err) {
      onNotice({ tone: "error", text: err instanceof Error ? err.message : "Failed." });
    }
  }

  async function handleAddKnowledgeNote(e: React.FormEvent) {
    e.preventDefault();
    if (!activeProjectId || !noteTitle.trim() || !noteContent.trim()) return;
    try {
      await saveProjectKnowledgeApi(activeProjectId, noteTitle.trim(), noteContent.trim());
      setNoteTitle("");
      setNoteContent("");
      await onRefresh();
      onNotice({ tone: "success", text: "Project knowledge Markdown note saved to Obsidian vault." });
    } catch (err) {
      onNotice({ tone: "error", text: err instanceof Error ? err.message : "Failed to save note." });
    }
  }

  async function handleOpenNote(slug: string) {
    try {
      const detail = await fetchVaultNoteDetail(slug);
      setSelectedNote(detail);
    } catch (err) {
      onNotice({ tone: "error", text: err instanceof Error ? err.message : "Failed to load note." });
    }
  }

  async function handleDeleteProject(proj: ProjectItem) {
    try {
      await deleteProjectApi(proj.id);
      setConfirmDeleteProjId(null);
      if (activeProjectId === proj.id) {
        onSelectProject(null);
      }
      await onRefresh();
      onNotice({ tone: "info", text: `Deleted project ${proj.name}.` });
    } catch (err) {
      onNotice({ tone: "error", text: err instanceof Error ? err.message : "Failed to delete project." });
    }
  }

  function locationLabel(m: MemoryItem): string {
    if (m.scope === "global") return "Global Memory";
    if (m.scope === "shared") return "Shared Knowledge";
    const projName = m.project_id ? projectNameById.get(m.project_id) : null;
    return projName ? `Project: ${projName}` : "Project Memory";
  }

  return (
    <section className="secondary-view" aria-labelledby="knowledge-heading">
      <header className="view-header">
        <div>
          <h2 id="knowledge-heading" className="view-title">
            Shared Memory &amp; Obsidian Knowledge
          </h2>
          <p className="view-subtitle">
            Organize Global Memory, Shared Knowledge, and strictly isolated Project Memory across
            all AI models.
          </p>
        </div>
        <div className="provider-verify-actions">
          <button
            type="button"
            className="primary-btn"
            onClick={() => {
              setEditingMemory(null);
              setMemoryModalOpen(true);
            }}
          >
            <BookmarkPlus size={14} aria-hidden="true" />
            <span>+ Add Memory</span>
          </button>
          <button type="button" className="secondary-btn" onClick={onNewProject}>
            <FolderPlus size={14} aria-hidden="true" />
            <span>New Project</span>
          </button>
        </div>
      </header>

      <div className="panel-card">
        <div className="info-card-top">
          <h3 className="card-heading">
            Saved Memories ({visibleMemories.length})
          </h3>
          <div className="history-search-wrap memory-search-wrap">
            <Search size={13} className="history-search-icon" aria-hidden="true" />
            <label htmlFor="memory-search" className="sr-only">
              Search memory and vault
            </label>
            <input
              id="memory-search"
              type="search"
              className="history-search-input"
              placeholder="Search memory, tags, or project…"
              value={memSearch}
              onChange={(e) => setMemSearch(e.target.value)}
            />
          </div>
        </div>

        <div className="memory-filter-bar">
          <div className="settings-tabs" role="tablist" aria-label="Filter memories by scope">
            {(
              [
                ["all", "All"],
                ["global", "Global Memory"],
                ["shared", "Shared Knowledge"],
                ["project", "Projects"],
              ] as const
            ).map(([val, label]) => (
              <button
                key={val}
                type="button"
                role="tab"
                aria-selected={locationFilter === val}
                className={`settings-tab ${locationFilter === val ? "active" : ""}`}
                onClick={() => setLocationFilter(val)}
              >
                {label}
              </button>
            ))}
          </div>

          {(locationFilter === "all" || locationFilter === "project") && projects.length > 0 && (
            <select
              aria-label="Filter by project"
              className="dark-select memory-proj-filter"
              value={projectFilterId}
              onChange={(e) => setProjectFilterId(e.target.value)}
            >
              <option value="all">All Projects</option>
              {projects.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
          )}
        </div>

        {visibleMemories.length === 0 ? (
          <p className="muted-copy">
            No memories match this filter. Click <strong>+ Add Memory</strong> to create one.
          </p>
        ) : (
          <div className="stack-list">
            {visibleMemories.map((m) => (
              <div key={m.id} className="stack-row memory-entry-row">
                <div className="stack-row-info">
                  <div className="memory-badge-row">
                    <strong>{m.title}</strong>
                    <span className="mono-badge">{locationLabel(m)}</span>
                    {m.category && m.category !== "note" && (
                      <span className="mono-badge">{m.category}</span>
                    )}
                    <span
                      className={`state-pill ${m.status === "approved" ? "ready" : "unconfigured"}`}
                    >
                      {m.status.toUpperCase()}
                    </span>
                  </div>
                  <div className="memory-markdown-snippet">
                    <MarkdownMessage content={m.content} />
                  </div>
                  {(m.tags || []).length > 0 && (
                    <div className="memory-tags-row">
                      {(m.tags || []).map((tag) => (
                        <span key={tag} className="memory-tag-chip">
                          #{tag}
                        </span>
                      ))}
                    </div>
                  )}
                </div>
                <div className="row-actions always">
                  <button
                    type="button"
                    className="row-action-btn"
                    aria-label={`Edit ${m.title}`}
                    onClick={() => {
                      setEditingMemory(m);
                      setMemoryModalOpen(true);
                    }}
                  >
                    <Pencil size={13} aria-hidden="true" />
                  </button>
                  {m.status !== "approved" && (
                    <button
                      type="button"
                      className="row-action-btn confirm"
                      aria-label={`Approve ${m.title}`}
                      onClick={() => void handleMemoryStatus(m.id, "approved")}
                    >
                      <Check size={14} aria-hidden="true" />
                    </button>
                  )}
                  {m.status !== "rejected" && (
                    <button
                      type="button"
                      className="row-action-btn"
                      aria-label={`Reject ${m.title}`}
                      onClick={() => void handleMemoryStatus(m.id, "rejected")}
                    >
                      <X size={14} aria-hidden="true" />
                    </button>
                  )}
                  {confirmDeleteMemId === m.id ? (
                    <div className="delete-confirm-actions">
                      <button
                        type="button"
                        className="inline-confirm-btn danger"
                        onClick={() =>
                          void deleteMemoryApi(m.id).then(() => {
                            setConfirmDeleteMemId(null);
                            onNotice({ tone: "info", text: `Deleted memory "${m.title}".` });
                            return onRefresh();
                          })
                        }
                      >
                        Delete
                      </button>
                      <button
                        type="button"
                        className="inline-confirm-btn"
                        onClick={() => setConfirmDeleteMemId(null)}
                      >
                        Cancel
                      </button>
                    </div>
                  ) : (
                    <button
                      type="button"
                      className="row-action-btn danger"
                      aria-label={`Delete ${m.title}`}
                      onClick={() => setConfirmDeleteMemId(m.id)}
                    >
                      <Trash2 size={13} aria-hidden="true" />
                    </button>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      <div className="split-grid">
        <div className="panel-card">
          <div className="info-card-top">
            <h3 className="card-heading">
              {activeProject ? `Active Project: ${activeProject.name}` : "Projects"}
            </h3>
            {activeProject && (
              <button
                type="button"
                className="secondary-btn compact"
                onClick={() => onEditProject(activeProject)}
              >
                <FolderCog size={13} aria-hidden="true" />
                <span>Customize</span>
              </button>
            )}
          </div>

          {projects.length === 0 ? (
            <p className="muted-copy">No projects created yet. Create one to isolate chats and code folders.</p>
          ) : (
            <div className="stack-list">
              {projects.map((p) => (
                <div
                  key={p.id}
                  className={`stack-row ${activeProjectId === p.id ? "selected" : ""}`}
                >
                  <button
                    type="button"
                    className="stack-row-btn"
                    onClick={() => onSelectProject(p.id)}
                  >
                    <div className="stack-row-info">
                      <strong>{p.name}</strong>
                      {p.workspace_path && (
                        <span className="muted-copy mono truncate-text">{p.workspace_path}</span>
                      )}
                    </div>
                  </button>
                  {confirmDeleteProjId === p.id ? (
                    <div className="delete-confirm-actions">
                      <button
                        type="button"
                        className="inline-confirm-btn danger"
                        onClick={() => void handleDeleteProject(p)}
                      >
                        Delete
                      </button>
                      <button
                        type="button"
                        className="inline-confirm-btn"
                        onClick={() => setConfirmDeleteProjId(null)}
                      >
                        Cancel
                      </button>
                    </div>
                  ) : (
                    <button
                      type="button"
                      className="row-action-btn danger"
                      aria-label={`Delete ${p.name}`}
                      onClick={() => setConfirmDeleteProjId(p.id)}
                    >
                      <Trash2 size={13} aria-hidden="true" />
                    </button>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>

        {activeProject ? (
          <div className="panel-card">
            <h3 className="card-heading">Add Project Knowledge Note ({activeProject.name})</h3>
            <form className="inline-form" onSubmit={(e) => void handleAddKnowledgeNote(e)}>
              <input
                type="text"
                placeholder="Knowledge note title (e.g. API Architecture)…"
                value={noteTitle}
                onChange={(e) => setNoteTitle(e.target.value)}
              />
              <textarea
                rows={3}
                placeholder="Markdown content stored inside this project's Obsidian knowledge/ folder…"
                value={noteContent}
                onChange={(e) => setNoteContent(e.target.value)}
              />
              <button type="submit" className="secondary-btn">
                Save Knowledge Note
              </button>
            </form>
          </div>
        ) : (
          <div className="panel-card">
            <h3 className="card-heading">Obsidian Vault Notes ({visibleVaultNotes.length})</h3>
            <div className="stack-list">
              {visibleVaultNotes.map((n) => (
                <div key={n.relative_path} className="stack-row">
                  <button
                    type="button"
                    className="stack-row-btn"
                    onClick={() => void handleOpenNote(n.slug)}
                  >
                    <strong>{n.title}</strong>
                    <span className="mono-badge">{n.folder}</span>
                    <span className="muted-copy">{n.tags.map((t) => `#${t}`).join(" ")}</span>
                  </button>
                </div>
              ))}
            </div>

            {selectedNote && (
              <div className="vault-preview">
                <div className="info-card-top">
                  <strong>{selectedNote.title}</strong>
                  <span className="mono-badge">
                    Links: {selectedNote.wikilinks.length} · Backlinks: {selectedNote.backlinks.length}
                  </span>
                </div>
                <pre className="code-preview">{selectedNote.content}</pre>
              </div>
            )}
          </div>
        )}
      </div>

      {activeProject && (
        <div className="panel-card">
          <h3 className="card-heading">Obsidian Vault Notes ({visibleVaultNotes.length})</h3>
          <div className="stack-list">
            {visibleVaultNotes.map((n) => (
              <div key={n.relative_path} className="stack-row">
                <button
                  type="button"
                  className="stack-row-btn"
                  onClick={() => void handleOpenNote(n.slug)}
                >
                  <strong>{n.title}</strong>
                  <span className="mono-badge">{n.folder}</span>
                  <span className="muted-copy">{n.tags.map((t) => `#${t}`).join(" ")}</span>
                </button>
              </div>
            ))}
          </div>

          {selectedNote && (
            <div className="vault-preview">
              <div className="info-card-top">
                <strong>{selectedNote.title}</strong>
                <span className="mono-badge">
                  Links: {selectedNote.wikilinks.length} · Backlinks: {selectedNote.backlinks.length}
                </span>
              </div>
              <pre className="code-preview">{selectedNote.content}</pre>
            </div>
          )}
        </div>
      )}

      {memoryModalOpen && (
        <AddMemoryModal
          key={editingMemory?.id || "new-memory"}
          projects={projects}
          defaultProjectId={activeProjectId}
          editingMemory={editingMemory}
          onClose={() => setMemoryModalOpen(false)}
          onSaved={onRefresh}
          onNotice={onNotice}
        />
      )}
    </section>
  );
}
