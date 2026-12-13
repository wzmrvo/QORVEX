import { useEffect, useState } from "react";
import { Check, FileCode, X } from "lucide-react";
import { diffProjectFileApi, fetchProjectFilesApi, writeProjectFileApi } from "../api";
import type { NoticeState, ProjectItem, WorkspaceDiffResult, WorkspaceFileEntry } from "../types";

type ApplyCodeModalProps = {
  project: ProjectItem;
  code: string;
  pathHint: string;
  language: string;
  onClose: () => void;
  onApplied: () => void;
  onNotice: (notice: NoticeState) => void;
};

function suggestDefaultFilename(pathHint: string, language: string): string {
  if (pathHint.trim()) return pathHint.trim();
  const extMap: Record<string, string> = {
    python: "py",
    typescript: "ts",
    tsx: "tsx",
    javascript: "js",
    jsx: "jsx",
    json: "json",
    css: "css",
    html: "html",
    xml: "xml",
    markdown: "md",
    bash: "sh",
    powershell: "ps1",
    sql: "sql",
    yaml: "yml",
    go: "go",
    rust: "rs",
    java: "java",
    cpp: "cpp",
    csharp: "cs",
  };
  const ext = extMap[language.toLowerCase()] || "txt";
  return `snippet.${ext}`;
}

export function ApplyCodeModal({
  project,
  code,
  pathHint,
  language,
  onClose,
  onApplied,
  onNotice,
}: ApplyCodeModalProps) {
  const [targetPath, setTargetPath] = useState(() => suggestDefaultFilename(pathHint, language));
  const [projectFiles, setProjectFiles] = useState<WorkspaceFileEntry[]>([]);
  const [filesLoading, setFilesLoading] = useState(true);
  const [diffResult, setDiffResult] = useState<WorkspaceDiffResult | null>(null);
  const [diffLoading, setDiffLoading] = useState(false);
  const [diffError, setDiffError] = useState<string | null>(null);
  const [applying, setApplying] = useState(false);

  useEffect(() => {
    let active = true;
    fetchProjectFilesApi(project.id)
      .then((res) => {
        if (!active) return;
        const files = (res.entries || []).filter((entry) => entry.kind === "file");
        setProjectFiles(files);
        setFilesLoading(false);
      })
      .catch(() => {
        if (!active) return;
        setFilesLoading(false);
      });
    return () => {
      active = false;
    };
  }, [project.id]);

  useEffect(() => {
    const trimmed = targetPath.trim();
    if (!trimmed) return;
    let active = true;
    const timer = window.setTimeout(() => {
      setDiffLoading(true);
      setDiffError(null);
      diffProjectFileApi(project.id, trimmed, code)
        .then((res) => {
          if (!active) return;
          setDiffResult(res);
          setDiffLoading(false);
        })
        .catch((err) => {
          if (!active) return;
          setDiffResult(null);
          setDiffError(err instanceof Error ? err.message : "Could not compute diff.");
          setDiffLoading(false);
        });
    }, 180);

    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [project.id, targetPath, code]);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [onClose]);

  const trimmedPath = targetPath.trim();
  const matchedExisting = projectFiles.some((f) => f.relative_path === trimmedPath);

  const handleApply = async () => {
    if (!trimmedPath || applying) return;
    setApplying(true);
    setDiffError(null);
    try {
      const result = await writeProjectFileApi(project.id, trimmedPath, code);
      onNotice({
        tone: "success",
        text: `${result.created ? "Created" : "Updated"} ${result.relative_path} in ${project.name}.`,
      });
      onApplied();
      onClose();
    } catch (err) {
      setDiffError(err instanceof Error ? err.message : "Failed to apply file changes.");
    } finally {
      setApplying(false);
    }
  };

  const diffLines = diffResult?.diff ? diffResult.diff.split("\n") : [];

  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-labelledby="apply-code-title"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="modal-card modal-card-wide">
        <div className="modal-header">
          <div className="modal-title-wrap">
            <FileCode size={17} aria-hidden="true" />
            <h2 id="apply-code-title" className="modal-title">
              Review &amp; Apply Changes
            </h2>
          </div>
          <button
            type="button"
            className="icon-btn"
            aria-label="Close diff preview"
            onClick={onClose}
          >
            <X size={16} aria-hidden="true" />
          </button>
        </div>

        <p className="field-hint" style={{ margin: 0 }}>
          Target workspace: <strong>{project.name}</strong> (
          <code>{project.workspace_path}</code>). Review the diff below before writing to disk.
        </p>

        <div className="apply-path-grid">
          <label className="field-group">
            <span>Select existing file</span>
            <select
              value={matchedExisting ? trimmedPath : ""}
              disabled={filesLoading}
              onChange={(e) => {
                if (e.target.value) setTargetPath(e.target.value);
              }}
            >
              <option value="">
                {filesLoading ? "Loading workspace files..." : "Custom or new file path..."}
              </option>
              {projectFiles.map((file) => (
                <option key={file.relative_path} value={file.relative_path}>
                  {file.relative_path}
                </option>
              ))}
            </select>
          </label>

          <label className="field-group">
            <span>Target relative path</span>
            <input
              type="text"
              value={targetPath}
              placeholder="e.g. src/example.ts"
              onChange={(e) => setTargetPath(e.target.value)}
            />
          </label>
        </div>

        <div className="diff-status-row">
          {diffLoading && <span className="field-hint">Computing preview diff…</span>}
          {!diffLoading && diffResult && (
            <span
              className={`diff-status-pill ${
                !diffResult.exists
                  ? "is-new"
                  : diffResult.has_changes
                    ? "is-modified"
                    : "is-unchanged"
              }`}
            >
              {!diffResult.exists
                ? "New file will be created"
                : diffResult.has_changes
                  ? "Existing file will be updated"
                  : "No changes compared to disk"}
            </span>
          )}
          {diffError && <span className="diff-error-text">{diffError}</span>}
        </div>

        <div className="diff-preview-box" aria-label="Code diff preview">
          {!trimmedPath ? (
            <div className="diff-empty">Enter a relative file path to preview changes.</div>
          ) : diffLines.length > 0 ? (
            diffLines.map((line, index) => {
              let lineClass = "ctx";
              if (line.startsWith("+++") || line.startsWith("---")) lineClass = "meta";
              else if (line.startsWith("@@")) lineClass = "hunk";
              else if (line.startsWith("+")) lineClass = "add";
              else if (line.startsWith("-")) lineClass = "del";
              return (
                <div key={`${index}-${line.slice(0, 12)}`} className={`diff-line ${lineClass}`}>
                  {line || " "}
                </div>
              );
            })
          ) : (
            code.split("\n").map((line, index) => (
              <div key={`${index}-${line.slice(0, 12)}`} className="diff-line add">
                {`+ ${line}`}
              </div>
            ))
          )}
        </div>

        <div className="modal-actions">
          <button type="button" className="ghost-btn" onClick={onClose}>
            Reject
          </button>
          <div className="modal-actions-right">
            <button
              type="button"
              className="primary-btn"
              disabled={!trimmedPath || applying || diffLoading || diffResult?.has_changes === false}
              onClick={() => void handleApply()}
            >
              <Check size={14} aria-hidden="true" />
              <span>{applying ? "Applying..." : "Apply Changes"}</span>
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
