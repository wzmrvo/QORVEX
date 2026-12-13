import { useEffect, useMemo, useState } from "react";
import { AlertTriangle, BookmarkPlus, Eye, Pencil, Search, X } from "lucide-react";
import { createMemoryApi, updateMemoryApi } from "../api";
import type { MemoryItem, MemoryScope, NoticeState, ProjectItem } from "../types";
import { MarkdownMessage } from "./MarkdownMessage";

type MemoryLocation = "global" | "shared" | "project";

type AddMemoryModalProps = {
  projects: ProjectItem[];
  defaultProjectId: string | null;
  editingMemory: MemoryItem | null;
  onClose: () => void;
  onSaved: () => Promise<void>;
  onNotice: (n: NoticeState) => void;
};

const CATEGORY_OPTIONS = [
  { value: "note", label: "Note" },
  { value: "instruction", label: "Instruction" },
  { value: "preference", label: "Preference" },
  { value: "decision", label: "Architecture Decision" },
  { value: "procedure", label: "Procedure" },
  { value: "knowledge", label: "Reference Knowledge" },
] as const;

function resolveInitialLocation(
  editingMemory: MemoryItem | null,
  defaultProjectId: string | null
): MemoryLocation {
  if (editingMemory) {
    if (editingMemory.scope === "global") return "global";
    if (editingMemory.scope === "shared") return "shared";
    return "project";
  }
  return defaultProjectId ? "project" : "global";
}

export function AddMemoryModal({
  projects,
  defaultProjectId,
  editingMemory,
  onClose,
  onSaved,
  onNotice,
}: AddMemoryModalProps) {
  const initialLocation = resolveInitialLocation(editingMemory, defaultProjectId);
  const initialProjectId = editingMemory?.project_id ?? defaultProjectId ?? (projects[0]?.id || "");

  const [title, setTitle] = useState(editingMemory?.title || "");
  const [content, setContent] = useState(editingMemory?.content || "");
  const [contentPreview, setContentPreview] = useState(false);
  const [location, setLocation] = useState<MemoryLocation>(initialLocation);
  const [selectedProjectId, setSelectedProjectId] = useState(initialProjectId);
  const [projectSearch, setProjectSearch] = useState("");
  const [category, setCategory] = useState(
    editingMemory?.category ||
      (editingMemory?.scope === "decision"
        ? "decision"
        : editingMemory?.scope === "procedure"
          ? "procedure"
          : "note")
  );
  const [tagsText, setTagsText] = useState((editingMemory?.tags || []).join(", "));
  const [validationError, setValidationError] = useState<string | null>(null);
  const [confirmScopeMove, setConfirmScopeMove] = useState(false);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [onClose]);

  const filteredProjects = useMemo(() => {
    const q = projectSearch.trim().toLowerCase();
    if (!q) return projects;
    return projects.filter(
      (p) =>
        p.name.toLowerCase().includes(q) ||
        (p.workspace_path || "").toLowerCase().includes(q)
    );
  }, [projects, projectSearch]);

  const parsedTags = useMemo(() => {
    const seen: string[] = [];
    for (const part of tagsText.split(",")) {
      const cleaned = part.trim().replace(/^#+/, "");
      if (cleaned && !seen.includes(cleaned)) {
        seen.push(cleaned);
      }
    }
    return seen;
  }, [tagsText]);

  const scopeChanged = Boolean(
    editingMemory &&
      (initialLocation !== location ||
        (location === "project" && (editingMemory.project_id || "") !== selectedProjectId))
  );

  function resolveApiScope(): MemoryScope {
    if (location === "global") return "global";
    if (location === "shared") return "shared";
    if (category === "decision") return "decision";
    if (category === "procedure") return "procedure";
    return "project";
  }

  async function submitMemory(confirmedMove = false) {
    const cleanTitle = title.trim();
    const cleanContent = content.trim();
    if (!cleanTitle) {
      setValidationError("Enter a title for this memory.");
      return;
    }
    if (!cleanContent) {
      setValidationError("Enter the memory content before saving.");
      return;
    }
    if (location === "project" && !selectedProjectId) {
      setValidationError("Select a specific project for project-scoped memory.");
      return;
    }
    if (scopeChanged && !confirmedMove) {
      setValidationError(null);
      setConfirmScopeMove(true);
      return;
    }

    setValidationError(null);
    setSaving(true);
    const targetScope = resolveApiScope();
    const targetProjectId = location === "project" ? selectedProjectId : null;

    try {
      if (editingMemory) {
        await updateMemoryApi(editingMemory.id, {
          title: cleanTitle,
          content: cleanContent,
          scope: targetScope,
          project_id: targetProjectId,
          category,
          tags: parsedTags,
        });
        await onSaved();
        onNotice({
          tone: "success",
          text: `Memory "${cleanTitle}" updated and synced.`,
        });
      } else {
        await createMemoryApi({
          scope: targetScope,
          project_id: targetProjectId,
          title: cleanTitle,
          content: cleanContent,
          category,
          tags: parsedTags,
          status: "approved",
        });
        await onSaved();
        onNotice({
          tone: "success",
          text: `Memory "${cleanTitle}" saved and available to authorized AI providers.`,
        });
      }
      onClose();
    } catch (err) {
      setValidationError(err instanceof Error ? err.message : "Failed to save memory.");
    } finally {
      setSaving(false);
    }
  }

  const selectedProject = projects.find((p) => p.id === selectedProjectId) || null;

  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-labelledby="add-memory-modal-title"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="modal-card modal-card-wide">
        <div className="modal-header">
          <div className="modal-title-wrap">
            <BookmarkPlus size={17} aria-hidden="true" />
            <h2 id="add-memory-modal-title" className="modal-title">
              {editingMemory ? "Edit Memory" : "Add Memory"}
            </h2>
          </div>
          <button
            type="button"
            className="icon-btn"
            aria-label="Close memory modal"
            onClick={onClose}
          >
            <X size={16} aria-hidden="true" />
          </button>
        </div>

        <form
          className="inline-form"
          onSubmit={(e) => {
            e.preventDefault();
            void submitMemory(false);
          }}
        >
          <label className="field-group">
            <span>Memory Title</span>
            <input
              type="text"
              placeholder="e.g. FastAPI error handling standard"
              value={title}
              onChange={(e) => {
                setTitle(e.target.value);
                if (validationError) setValidationError(null);
              }}
              autoFocus
            />
          </label>

          <div className="field-group">
            <div className="memory-content-label-row">
              <span>Memory Content (Markdown supported)</span>
              <div className="memory-preview-toggle">
                <button
                  type="button"
                  className={`mini-tab-btn ${!contentPreview ? "active" : ""}`}
                  onClick={() => setContentPreview(false)}
                >
                  <Pencil size={12} aria-hidden="true" />
                  <span>Write</span>
                </button>
                <button
                  type="button"
                  className={`mini-tab-btn ${contentPreview ? "active" : ""}`}
                  onClick={() => setContentPreview(true)}
                >
                  <Eye size={12} aria-hidden="true" />
                  <span>Preview</span>
                </button>
              </div>
            </div>

            {contentPreview ? (
              <div className="md-file-preview memory-md-preview">
                {content.trim() ? (
                  <MarkdownMessage content={content} />
                ) : (
                  <span className="muted-copy">Nothing to preview yet.</span>
                )}
              </div>
            ) : (
              <textarea
                rows={6}
                placeholder="Write instructions, architecture decisions, conventions, or notes..."
                value={content}
                onChange={(e) => {
                  setContent(e.target.value);
                  if (validationError) setValidationError(null);
                }}
              />
            )}
          </div>

          <div className="apply-path-grid">
            <label className="field-group">
              <span>Memory Location</span>
              <select
                value={location}
                onChange={(e) => {
                  const nextLoc = e.target.value as MemoryLocation;
                  setLocation(nextLoc);
                  setConfirmScopeMove(false);
                  if (nextLoc === "project" && !selectedProjectId && projects[0]) {
                    setSelectedProjectId(projects[0].id);
                  }
                }}
              >
                <option value="global">Global Memory (all authorized projects)</option>
                <option value="shared">Shared Knowledge (reference pool)</option>
                <option value="project">Individual Project (strictly isolated)</option>
              </select>
            </label>

            <label className="field-group">
              <span>Category (Optional)</span>
              <select value={category} onChange={(e) => setCategory(e.target.value)}>
                {CATEGORY_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </label>
          </div>

          {location === "project" && (
            <div className="field-group project-selector-box">
              <span>Target Project</span>
              {projects.length === 0 ? (
                <p className="field-hint" style={{ margin: 0 }}>
                  No projects created yet. Create a project first or choose Global Memory.
                </p>
              ) : (
                <>
                  {projects.length > 4 && (
                    <div className="history-search-wrap" style={{ marginBottom: 4 }}>
                      <Search size={13} className="history-search-icon" aria-hidden="true" />
                      <input
                        type="search"
                        className="history-search-input"
                        placeholder="Search projects..."
                        value={projectSearch}
                        onChange={(e) => setProjectSearch(e.target.value)}
                      />
                    </div>
                  )}
                  <select
                    aria-label="Target Project"
                    value={selectedProjectId}
                    onChange={(e) => {
                      setSelectedProjectId(e.target.value);
                      setConfirmScopeMove(false);
                      if (validationError) setValidationError(null);
                    }}
                  >
                    <option value="">Select a project...</option>
                    {filteredProjects.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.name}
                        {p.workspace_path ? ` — ${p.workspace_path}` : ""}
                      </option>
                    ))}
                  </select>
                  {selectedProject && (
                    <span className="field-hint">
                      Isolated exclusively to <strong>{selectedProject.name}</strong>; never shared with other projects.
                    </span>
                  )}
                </>
              )}
            </div>
          )}

          <label className="field-group">
            <span>Tags (Optional, comma-separated)</span>
            <input
              type="text"
              placeholder="e.g. architecture, api, auth"
              value={tagsText}
              onChange={(e) => setTagsText(e.target.value)}
            />
          </label>

          {parsedTags.length > 0 && (
            <div className="memory-tags-row">
              {parsedTags.map((tag) => (
                <span key={tag} className="memory-tag-chip">
                  #{tag}
                </span>
              ))}
            </div>
          )}

          {editingMemory && (
            <p className="field-hint" style={{ margin: 0 }}>
              Created: {editingMemory.created_at ? new Date(editingMemory.created_at).toLocaleString() : "Auto"} ·
              Updated: {new Date(editingMemory.updated_at).toLocaleString()}
            </p>
          )}

          {validationError && <div className="diff-error-text">{validationError}</div>}

          {confirmScopeMove && (
            <div className="scope-move-warning" role="alert">
              <AlertTriangle size={15} aria-hidden="true" />
              <div style={{ flex: 1 }}>
                <strong>Confirm scope change:</strong> Moving this memory updates AI access
                permissions and Obsidian vault files immediately.
              </div>
              <div className="delete-confirm-actions">
                <button
                  type="button"
                  className="primary-btn compact"
                  disabled={saving}
                  onClick={() => void submitMemory(true)}
                >
                  Confirm Move
                </button>
                <button
                  type="button"
                  className="ghost-btn compact"
                  onClick={() => setConfirmScopeMove(false)}
                >
                  Keep Scope
                </button>
              </div>
            </div>
          )}

          <div className="modal-actions">
            <button type="button" className="ghost-btn" onClick={onClose}>
              Cancel
            </button>
            <div className="modal-actions-right">
              <button type="submit" className="primary-btn" disabled={saving}>
                <span>{saving ? "Saving..." : editingMemory ? "Save Changes" : "Save Memory"}</span>
              </button>
            </div>
          </div>
        </form>
      </div>
    </div>
  );
}
