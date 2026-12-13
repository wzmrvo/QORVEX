import { useCallback, useEffect, useState } from "react";
import { Eye, FileCode, Folder, GitCompare, Paperclip, RefreshCw, Save, Search, X } from "lucide-react";
import {
  diffProjectFileApi,
  fetchProjectFilesApi,
  readProjectFileApi,
  writeProjectFileApi,
} from "../api";
import type { NoticeState, ProjectItem, WorkspaceFileEntry } from "../types";
import { MarkdownMessage } from "./MarkdownMessage";

type WorkspaceFilesPanelProps = {
  project: ProjectItem;
  attachedFiles: string[];
  onToggleAttachFile: (relPath: string) => void;
  onEditFolder: () => void;
  onNotice: (n: NoticeState) => void;
};

export function WorkspaceFilesPanel({
  project,
  attachedFiles,
  onToggleAttachFile,
  onEditFolder,
  onNotice,
}: WorkspaceFilesPanelProps) {
  const [entries, setEntries] = useState<WorkspaceFileEntry[]>([]);
  const [loadingTree, setLoadingTree] = useState(false);
  const [fileFilter, setFileFilter] = useState("");
  const [selectedPath, setSelectedPath] = useState<string | null>(null);
  const [originalContent, setOriginalContent] = useState("");
  const [draftContent, setDraftContent] = useState("");
  const [previewMarkdown, setPreviewMarkdown] = useState(false);
  const [diffText, setDiffText] = useState<string | null>(null);
  const [busyFile, setBusyFile] = useState(false);
  const [newFilePath, setNewFilePath] = useState("");

  const loadTree = useCallback(async () => {
    if (!project.workspace_path) return;
    setLoadingTree(true);
    try {
      const res = await fetchProjectFilesApi(project.id);
      setEntries(res.entries || []);
    } catch (err) {
      onNotice({
        tone: "error",
        text: err instanceof Error ? err.message : "Could not load workspace folder.",
      });
    } finally {
      setLoadingTree(false);
    }
  }, [project.id, project.workspace_path, onNotice]);

  useEffect(() => {
    if (!project.workspace_path) return;
    let cancelled = false;
    fetchProjectFilesApi(project.id)
      .then((res) => {
        if (!cancelled) {
          setEntries(res.entries || []);
          setLoadingTree(false);
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setLoadingTree(false);
          onNotice({
            tone: "error",
            text: err instanceof Error ? err.message : "Could not load workspace folder.",
          });
        }
      });
    return () => {
      cancelled = true;
    };
  }, [project.id, project.workspace_path, onNotice]);

  async function openFile(relPath: string) {
    setBusyFile(true);
    setDiffText(null);
    setPreviewMarkdown(false);
    try {
      const res = await readProjectFileApi(project.id, relPath);
      setSelectedPath(res.relative_path);
      setOriginalContent(res.content);
      setDraftContent(res.content);
    } catch (err) {
      onNotice({
        tone: "error",
        text: err instanceof Error ? err.message : "Could not read file.",
      });
    } finally {
      setBusyFile(false);
    }
  }

  function handleCreateNewFile(e: React.FormEvent) {
    e.preventDefault();
    const trimmed = newFilePath.trim().replace(/^\/+/, "");
    if (!trimmed) return;
    setSelectedPath(trimmed);
    setOriginalContent("");
    setDraftContent("");
    setDiffText(null);
    setPreviewMarkdown(false);
    setNewFilePath("");
  }

  async function handlePreviewDiff() {
    if (!selectedPath) return;
    setBusyFile(true);
    try {
      const res = await diffProjectFileApi(project.id, selectedPath, draftContent);
      setDiffText(res.diff || "No changes compared to disk.");
    } catch (err) {
      onNotice({
        tone: "error",
        text: err instanceof Error ? err.message : "Could not compute diff.",
      });
    } finally {
      setBusyFile(false);
    }
  }

  async function handleSaveFile() {
    if (!selectedPath) return;
    setBusyFile(true);
    try {
      const res = await writeProjectFileApi(project.id, selectedPath, draftContent);
      setOriginalContent(draftContent);
      setDiffText(res.diff || null);
      await loadTree();
      onNotice({
        tone: "success",
        text: `${res.created ? "Created" : "Saved"} ${res.relative_path}.`,
      });
    } catch (err) {
      onNotice({
        tone: "error",
        text: err instanceof Error ? err.message : "Save failed.",
      });
    } finally {
      setBusyFile(false);
    }
  }

  const isDirty = selectedPath !== null && draftContent !== originalContent;
  const isMarkdown = selectedPath?.toLowerCase().endsWith(".md") ?? false;
  const q = fileFilter.trim().toLowerCase();
  const visibleEntries = q
    ? entries.filter(
        (entry) =>
          entry.relative_path.toLowerCase().includes(q) ||
          entry.name.toLowerCase().includes(q)
      )
    : entries;

  return (
    <aside className="workspace-drawer" aria-label="Project workspace explorer">
      <div className="drawer-header">
        <div className="drawer-title-group">
          <h2 className="inspector-heading">Project Files</h2>
          <span className="drawer-path mono" title={project.workspace_path}>
            {project.workspace_path}
          </span>
        </div>
        <div className="drawer-header-actions">
          <button
            type="button"
            className="row-action-btn"
            aria-label="Refresh files"
            title="Refresh files"
            onClick={() => void loadTree()}
          >
            <RefreshCw size={13} aria-hidden="true" />
          </button>
          <button type="button" className="secondary-btn compact" onClick={onEditFolder}>
            Customize
          </button>
        </div>
      </div>

      <div className="drawer-search-row">
        <div className="history-search-wrap">
          <Search size={13} className="history-search-icon" aria-hidden="true" />
          <label htmlFor="workspace-file-search" className="sr-only">
            Search project files
          </label>
          <input
            id="workspace-file-search"
            type="search"
            className="history-search-input"
            placeholder="Search files…"
            value={fileFilter}
            onChange={(e) => setFileFilter(e.target.value)}
          />
        </div>
        <form className="drawer-new-file" onSubmit={handleCreateNewFile}>
          <input
            type="text"
            className="history-search-input mono"
            placeholder="+ New file path (e.g. notes.md)…"
            value={newFilePath}
            onChange={(e) => setNewFilePath(e.target.value)}
          />
        </form>
      </div>

      <div className="workspace-tree" role="tree" aria-label="Files in project folder">
        {loadingTree ? (
          <div className="history-empty">Scanning folder…</div>
        ) : visibleEntries.length === 0 ? (
          <div className="history-empty">
            {q ? "No matching files." : "No readable files found in folder."}
          </div>
        ) : (
          visibleEntries.map((entry) => {
            const isSelected = selectedPath === entry.relative_path;
            const isAttached = attachedFiles.includes(entry.relative_path);
            return (
              <div
                key={entry.relative_path}
                className={`tree-row ${isSelected ? "selected" : ""}`}
                style={{ paddingLeft: `${8 + (entry.depth - 1) * 12}px` }}
              >
                {entry.kind === "dir" ? (
                  <div className="tree-dir-label">
                    <Folder size={13} aria-hidden="true" />
                    <span className="truncate-text">{entry.name}</span>
                  </div>
                ) : (
                  <>
                    <button
                      type="button"
                      className="tree-file-btn"
                      title={entry.relative_path}
                      onClick={() => void openFile(entry.relative_path)}
                    >
                      <FileCode size={13} aria-hidden="true" />
                      <span className="truncate-text">{entry.name}</span>
                    </button>
                    <button
                      type="button"
                      className={`row-action-btn ${isAttached ? "confirm" : ""}`}
                      aria-label={
                        isAttached
                          ? `Detach ${entry.relative_path}`
                          : `Attach ${entry.relative_path} to chat`
                      }
                      title={isAttached ? "Attached to chat" : "Attach to chat"}
                      onClick={() => onToggleAttachFile(entry.relative_path)}
                    >
                      <Paperclip size={12} aria-hidden="true" />
                    </button>
                  </>
                )}
              </div>
            );
          })
        )}
      </div>

      {selectedPath && (
        <div className="workspace-editor-card">
          <div className="editor-toolbar">
            <div className="editor-path-wrap">
              <span className="mono truncate-text" title={selectedPath}>
                {selectedPath}
              </span>
              {isDirty && <span className="unsaved-pill">Unsaved</span>}
            </div>
            <div className="editor-toolbar-btns">
              {isMarkdown && (
                <button
                  type="button"
                  className="secondary-btn compact"
                  onClick={() => setPreviewMarkdown((p) => !p)}
                >
                  <Eye size={12} aria-hidden="true" />
                  <span>{previewMarkdown ? "Edit" : "Preview"}</span>
                </button>
              )}
              <button
                type="button"
                className="row-action-btn"
                aria-label="Close file editor"
                onClick={() => {
                  setSelectedPath(null);
                  setDiffText(null);
                }}
              >
                <X size={13} aria-hidden="true" />
              </button>
            </div>
          </div>

          {isMarkdown && previewMarkdown ? (
            <div className="md-file-preview">
              <MarkdownMessage content={draftContent} />
            </div>
          ) : (
            <textarea
              className="code-editor-textarea mono"
              rows={11}
              spellCheck={false}
              value={draftContent}
              disabled={busyFile}
              onChange={(e) => setDraftContent(e.target.value)}
            />
          )}

          <div className="editor-actions">
            <button
              type="button"
              className="secondary-btn compact"
              disabled={busyFile}
              onClick={() => onToggleAttachFile(selectedPath)}
            >
              <Paperclip size={12} aria-hidden="true" />
              <span>{attachedFiles.includes(selectedPath) ? "Attached" : "Attach"}</span>
            </button>
            <button
              type="button"
              className="secondary-btn compact"
              disabled={busyFile}
              onClick={() => void handlePreviewDiff()}
            >
              <GitCompare size={12} aria-hidden="true" />
              <span>Diff</span>
            </button>
            <button
              type="button"
              className="send-btn compact"
              disabled={busyFile || !isDirty}
              onClick={() => void handleSaveFile()}
            >
              <Save size={12} aria-hidden="true" />
              <span>Save</span>
            </button>
          </div>

          {diffText !== null && (
            <pre className="diff-preview mono" aria-label="File diff preview">
              {diffText}
            </pre>
          )}
        </div>
      )}
    </aside>
  );
}
