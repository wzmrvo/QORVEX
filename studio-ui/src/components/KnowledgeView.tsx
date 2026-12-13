import { useState } from "react";
import { Check, Plus, Trash2, X } from "lucide-react";
import {
  createMemoryApi,
  createProjectApi,
  deleteMemoryApi,
  deleteProjectApi,
  fetchVaultNoteDetail,
  updateMemoryApi,
} from "../api";
import type {
  MemoryItem,
  NoticeState,
  ProjectItem,
  VaultNoteDetail,
  VaultNoteSummary,
} from "../types";

type KnowledgeViewProps = {
  projects: ProjectItem[];
  memories: MemoryItem[];
  vaultNotes: VaultNoteSummary[];
  activeProjectId: string | null;
  onRefresh: () => Promise<void>;
  onNotice: (n: NoticeState) => void;
};

export function KnowledgeView({
  projects,
  memories,
  vaultNotes,
  activeProjectId,
  onRefresh,
  onNotice,
}: KnowledgeViewProps) {
  const [projName, setProjName] = useState("");
  const [projDesc, setProjDesc] = useState("");
  const [memTitle, setMemTitle] = useState("");
  const [memContent, setMemContent] = useState("");
  const [memScope, setMemScope] = useState<"global" | "project" | "procedure" | "decision">("global");
  const [selectedNote, setSelectedNote] = useState<VaultNoteDetail | null>(null);

  async function handleAddProject(e: React.FormEvent) {
    e.preventDefault();
    if (!projName.trim()) return;
    try {
      await createProjectApi(projName, projDesc);
      setProjName("");
      setProjDesc("");
      await onRefresh();
      onNotice({ tone: "success", text: "Project created." });
    } catch (err) {
      onNotice({ tone: "error", text: err instanceof Error ? err.message : "Failed." });
    }
  }

  async function handleAddMemory(e: React.FormEvent) {
    e.preventDefault();
    if (!memTitle.trim() || !memContent.trim()) return;
    try {
      await createMemoryApi({
        scope: memScope,
        title: memTitle,
        content: memContent,
        project_id: memScope === "project" ? activeProjectId : null,
        status: "candidate",
      });
      setMemTitle("");
      setMemContent("");
      await onRefresh();
      onNotice({ tone: "info", text: "Candidate memory saved. Approve it to include in AI context." });
    } catch (err) {
      onNotice({ tone: "error", text: err instanceof Error ? err.message : "Failed." });
    }
  }

  async function handleMemoryStatus(id: string, status: "approved" | "rejected") {
    try {
      await updateMemoryApi(id, { status });
      await onRefresh();
      onNotice({ tone: "success", text: `Memory marked ${status}.` });
    } catch (err) {
      onNotice({ tone: "error", text: err instanceof Error ? err.message : "Failed." });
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

  return (
    <section className="secondary-view" aria-labelledby="knowledge-heading">
      <header className="view-header">
        <div>
          <h2 id="knowledge-heading" className="view-title">
            Shared Memory, Projects & Obsidian Vault
          </h2>
          <p className="view-subtitle">
            Candidate memories require explicit approval before QORVEX shares them across OpenAI,
            Anthropic Claude, and Google Gemini.
          </p>
        </div>
      </header>

      <div className="split-grid">
        <div className="panel-card">
          <h3 className="card-heading">Projects ({projects.length})</h3>
          <form className="inline-form" onSubmit={(e) => void handleAddProject(e)}>
            <input
              type="text"
              placeholder="New project name…"
              value={projName}
              onChange={(e) => setProjName(e.target.value)}
            />
            <input
              type="text"
              placeholder="Description (optional)…"
              value={projDesc}
              onChange={(e) => setProjDesc(e.target.value)}
            />
            <button type="submit" className="secondary-btn">
              <Plus size={14} aria-hidden="true" />
              <span>Add Project</span>
            </button>
          </form>

          <div className="stack-list">
            {projects.map((p) => (
              <div key={p.id} className="stack-row">
                <div className="stack-row-info">
                  <strong>{p.name}</strong>
                  {p.description && <span className="muted-copy">{p.description}</span>}
                </div>
                <button
                  type="button"
                  className="row-action-btn danger"
                  aria-label={`Delete ${p.name}`}
                  onClick={() => void deleteProjectApi(p.id).then(onRefresh)}
                >
                  <Trash2 size={13} aria-hidden="true" />
                </button>
              </div>
            ))}
          </div>
        </div>

        <div className="panel-card">
          <h3 className="card-heading">Propose Shared Memory</h3>
          <form className="inline-form" onSubmit={(e) => void handleAddMemory(e)}>
            <select
              aria-label="Memory scope"
              className="dark-select"
              value={memScope}
              onChange={(e) =>
                setMemScope(e.target.value as "global" | "project" | "procedure" | "decision")
              }
            >
              <option value="global">Global User Memory</option>
              <option value="project">Active Project Memory</option>
              <option value="decision">Development Decision</option>
              <option value="procedure">Procedure</option>
            </select>
            <input
              type="text"
              placeholder="Memory title…"
              value={memTitle}
              onChange={(e) => setMemTitle(e.target.value)}
            />
            <textarea
              rows={3}
              placeholder="Concise memory fact or preference…"
              value={memContent}
              onChange={(e) => setMemContent(e.target.value)}
            />
            <button type="submit" className="send-btn">
              Save Candidate Memory
            </button>
          </form>
        </div>
      </div>

      <div className="panel-card">
        <h3 className="card-heading">Memory Approval Queue ({memories.length})</h3>
        {memories.length === 0 ? (
          <p className="muted-copy">No memories saved yet.</p>
        ) : (
          <div className="stack-list">
            {memories.map((m) => (
              <div key={m.id} className="stack-row">
                <div className="stack-row-info">
                  <div>
                    <strong>{m.title}</strong>{" "}
                    <span className="mono-badge">{m.scope}</span>{" "}
                    <span className={`state-pill ${m.status === "approved" ? "ready" : "unconfigured"}`}>
                      {m.status.toUpperCase()}
                    </span>
                  </div>
                  <p className="muted-copy">{m.content}</p>
                </div>
                <div className="row-actions always">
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
                  <button
                    type="button"
                    className="row-action-btn danger"
                    aria-label={`Delete ${m.title}`}
                    onClick={() => void deleteMemoryApi(m.id).then(onRefresh)}
                  >
                    <Trash2 size={13} aria-hidden="true" />
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      <div className="panel-card">
        <h3 className="card-heading">Obsidian Vault Notes ({vaultNotes.length})</h3>
        <div className="stack-list">
          {vaultNotes.map((n) => (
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
    </section>
  );
}
