import { useEffect, useState } from "react";
import { Archive, FolderOpen, FolderPlus, Pin, Search, X } from "lucide-react";
import {
  createProjectApi,
  createWorkspaceFolderApi,
  inspectWorkspaceFolderApi,
  pickNativeFolderApi,
  updateProjectApi,
} from "../api";
import type { FolderInspectResult, ProjectItem } from "../types";

const TEMPLATE_PRESETS: Array<{
  id: string;
  label: string;
  description: string;
  instructions: string;
}> = [
  { id: "blank", label: "Blank Project", description: "", instructions: "" },
  {
    id: "web_app",
    label: "Web Application (React / FastAPI)",
    description: "Full-stack web app with isolated docs and workspace code editing.",
    instructions: "Keep components modular, validate payloads strictly, and preview diffs before edits.",
  },
  {
    id: "python_service",
    label: "Python Service / API",
    description: "Python backend service with automated unit tests.",
    instructions: "Follow Python 3.13 typing, protect secrets server-side, and run unittest checks.",
  },
  {
    id: "research_vault",
    label: "Obsidian Research & Docs",
    description: "Markdown knowledge & study workspace.",
    instructions: "Organize knowledge clearly with verified source attribution.",
  },
];

type ProjectModalProps = {
  open: boolean;
  editingProject: ProjectItem | null;
  onClose: () => void;
  onSaved: (project: ProjectItem) => Promise<void>;
};

export function ProjectModal({
  open,
  editingProject,
  onClose,
  onSaved,
}: ProjectModalProps) {
  const [name, setName] = useState(editingProject?.name || "");
  const [description, setDescription] = useState(editingProject?.description || "");
  const [workspacePath, setWorkspacePath] = useState(editingProject?.workspace_path || "");
  const [instructions, setInstructions] = useState(editingProject?.instructions || "");
  const [template, setTemplate] = useState(editingProject?.template || "blank");
  const [pinned, setPinned] = useState(Boolean(editingProject?.pinned));
  const [pickingFolder, setPickingFolder] = useState(false);
  const [inspectingFolder, setInspectingFolder] = useState(false);
  const [folderInspection, setFolderInspection] = useState<FolderInspectResult | null>(null);

  const [newFolderOpen, setNewFolderOpen] = useState(false);
  const [parentPath, setParentPath] = useState(editingProject?.workspace_path || "");
  const [newFolderName, setNewFolderName] = useState("");
  const [creatingFolder, setCreatingFolder] = useState(false);

  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") onClose();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open) return null;

  async function handleChooseFolder() {
    setPickingFolder(true);
    setError(null);
    try {
      const res = await pickNativeFolderApi();
      if (!res.cancelled && res.path) {
        setWorkspacePath(res.path);
        if (!parentPath) setParentPath(res.path);
        const info = await inspectWorkspaceFolderApi(res.path).catch(() => null);
        if (info) {
          setFolderInspection(info);
          if (!name.trim()) setName(info.suggested_name);
        }
      }
    } catch (err) {
      setError(
        err instanceof Error
          ? `${err.message} You can paste an absolute folder path manually below.`
          : "Folder picker unavailable. Paste an absolute folder path manually."
      );
    } finally {
      setPickingFolder(false);
    }
  }

  async function handleInspectFolder() {
    if (!workspacePath.trim()) return;
    setInspectingFolder(true);
    setError(null);
    try {
      const info = await inspectWorkspaceFolderApi(workspacePath.trim());
      setFolderInspection(info);
      if (!name.trim()) setName(info.suggested_name);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not inspect folder.");
    } finally {
      setInspectingFolder(false);
    }
  }

  async function handleCreateSubfolder() {
    if (!parentPath.trim() || !newFolderName.trim()) return;
    setCreatingFolder(true);
    setError(null);
    try {
      const res = await createWorkspaceFolderApi(parentPath.trim(), newFolderName.trim());
      setWorkspacePath(res.path);
      setNewFolderName("");
      setNewFolderOpen(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not create folder.");
    } finally {
      setCreatingFolder(false);
    }
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!name.trim() || saving) return;
    setSaving(true);
    setError(null);
    try {
      const saved = editingProject
        ? await updateProjectApi(editingProject.id, {
            name: name.trim(),
            description: description.trim(),
            workspace_path: workspacePath.trim(),
            instructions: instructions.trim(),
            pinned,
          })
        : await createProjectApi(
            name.trim(),
            description.trim(),
            workspacePath.trim(),
            instructions.trim(),
            template,
            pinned
          );
      await onSaved(saved);
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save project.");
    } finally {
      setSaving(false);
    }
  }

  async function handleToggleArchive() {
    if (!editingProject || saving) return;
    setSaving(true);
    setError(null);
    try {
      const saved = await updateProjectApi(editingProject.id, {
        archived: !editingProject.archived,
      });
      await onSaved(saved);
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not update project.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="modal-backdrop" role="presentation" onClick={onClose}>
      <div
        className="modal-card"
        role="dialog"
        aria-modal="true"
        aria-labelledby="project-modal-title"
        onClick={(e) => e.stopPropagation()}
      >
        <header className="modal-header">
          <div className="modal-title-wrap">
            <FolderOpen size={17} aria-hidden="true" />
            <h2 id="project-modal-title" className="modal-title">
              {editingProject ? "Customize Project" : "New Isolated Project"}
            </h2>
          </div>
          <button
            type="button"
            className="icon-button"
            aria-label="Close modal"
            onClick={onClose}
          >
            <X size={16} aria-hidden="true" />
          </button>
        </header>

        <form className="inline-form" onSubmit={(e) => void handleSubmit(e)}>
          {!editingProject && (
            <div className="field-group">
              <label htmlFor="proj-template">Project Template</label>
              <select
                id="proj-template"
                className="dark-select"
                value={template}
                onChange={(e) => {
                  const nextId = e.target.value;
                  setTemplate(nextId);
                  const preset = TEMPLATE_PRESETS.find((t) => t.id === nextId);
                  if (preset) {
                    if (!description.trim() && preset.description) {
                      setDescription(preset.description);
                    }
                    if (!instructions.trim() && preset.instructions) {
                      setInstructions(preset.instructions);
                    }
                  }
                }}
              >
                {TEMPLATE_PRESETS.map((t) => (
                  <option key={t.id} value={t.id}>
                    {t.label}
                  </option>
                ))}
              </select>
            </div>
          )}

          <div className="field-group">
            <label htmlFor="proj-name">Project Name</label>
            <input
              id="proj-name"
              type="text"
              required
              autoFocus
              placeholder="e.g. QORVEX Backend, Thesis Notes…"
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
          </div>

          <div className="field-group">
            <label htmlFor="proj-folder">Project Folder (optional)</label>
            <div className="folder-picker-row">
              <input
                id="proj-folder"
                type="text"
                className="mono"
                placeholder="Select or paste folder path…"
                value={workspacePath}
                onChange={(e) => setWorkspacePath(e.target.value)}
              />
              <button
                type="button"
                className="secondary-btn compact"
                disabled={pickingFolder}
                onClick={() => void handleChooseFolder()}
              >
                <FolderOpen size={13} aria-hidden="true" />
                <span>{pickingFolder ? "Opening…" : "Choose Folder…"}</span>
              </button>
              <button
                type="button"
                className="secondary-btn compact"
                onClick={() => setNewFolderOpen((prev) => !prev)}
              >
                <FolderPlus size={13} aria-hidden="true" />
                <span>New Folder</span>
              </button>
              <button
                type="button"
                className="secondary-btn compact"
                disabled={inspectingFolder || !workspacePath.trim()}
                onClick={() => void handleInspectFolder()}
              >
                <Search size={13} aria-hidden="true" />
                <span>{inspectingFolder ? "Inspecting…" : "Inspect"}</span>
              </button>
            </div>
            <span className="field-hint">
              QORVEX only accesses files inside this authorized directory (.env and keys stay blocked).
            </span>
          </div>

          {folderInspection && (
            <div className="new-folder-box">
              <div className="info-card-top">
                <strong>Stack: {folderInspection.project_type}</strong>
                <span className="mono-badge">{folderInspection.file_count} files inspected</span>
              </div>
              {folderInspection.config_files.length > 0 && (
                <div className="field-hint mono">
                  Configs: {folderInspection.config_files.join(", ")}
                </div>
              )}
              {folderInspection.skipped_dirs.length > 0 && (
                <div className="field-hint">
                  Auto-excluded: {folderInspection.skipped_dirs.join(", ")}
                </div>
              )}
            </div>
          )}

          {newFolderOpen && (
            <div className="new-folder-box">
              <div className="field-group">
                <label htmlFor="parent-folder">Parent Directory</label>
                <input
                  id="parent-folder"
                  type="text"
                  className="mono"
                  placeholder="e.g. C:\Users\Admin\Projects"
                  value={parentPath}
                  onChange={(e) => setParentPath(e.target.value)}
                />
              </div>
              <div className="field-group">
                <label htmlFor="new-folder-name">New Folder Name</label>
                <div className="folder-picker-row">
                  <input
                    id="new-folder-name"
                    type="text"
                    className="mono"
                    placeholder="my-new-project"
                    value={newFolderName}
                    onChange={(e) => setNewFolderName(e.target.value)}
                  />
                  <button
                    type="button"
                    className="secondary-btn compact"
                    disabled={creatingFolder || !parentPath.trim() || !newFolderName.trim()}
                    onClick={() => void handleCreateSubfolder()}
                  >
                    {creatingFolder ? "Creating…" : "Create"}
                  </button>
                </div>
              </div>
            </div>
          )}

          <div className="field-group">
            <label htmlFor="proj-desc">Description (optional)</label>
            <input
              id="proj-desc"
              type="text"
              placeholder="Goals, stack, or project summary…"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
            />
          </div>

          <div className="field-group">
            <label htmlFor="proj-instructions">Project Instructions (shared across all AI models)</label>
            <textarea
              id="proj-instructions"
              rows={3}
              placeholder="Conventions, tech stack rules, or tone all AI models must follow in this project…"
              value={instructions}
              onChange={(e) => setInstructions(e.target.value)}
            />
          </div>

          <label className="checkbox-inline">
            <input
              type="checkbox"
              checked={pinned}
              onChange={(e) => setPinned(e.target.checked)}
            />
            <Pin size={13} aria-hidden="true" />
            <span>Pin project for quick access</span>
          </label>

          {error && (
            <div className="notice-banner error" role="alert">
              <span>{error}</span>
            </div>
          )}

          <div className="modal-actions">
            {editingProject && (
              <button
                type="button"
                className="secondary-btn compact"
                disabled={saving}
                onClick={() => void handleToggleArchive()}
              >
                <Archive size={13} aria-hidden="true" />
                <span>{editingProject.archived ? "Restore" : "Archive"}</span>
              </button>
            )}
            <div className="modal-actions-right">
              <button type="button" className="secondary-btn" onClick={onClose}>
                Cancel
              </button>
              <button type="submit" className="send-btn" disabled={saving || !name.trim()}>
                {saving ? "Saving…" : editingProject ? "Save Changes" : "Create Project"}
              </button>
            </div>
          </div>
        </form>
      </div>
    </div>
  );
}
