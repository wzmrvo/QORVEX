import { useEffect, useRef, useState } from "react";
import {
  AlertCircle,
  BookmarkPlus,
  Check,
  ChevronDown,
  Copy,
  FileCode,
  FileText,
  Folder,
  FolderOpen,
  FolderPlus,
  Monitor,
  Pencil,
  Plus,
  RotateCcw,
  Send,
  Square,
  Terminal,
  Upload,
  Wand2,
  X,
} from "lucide-react";
import {
  analyzeDocumentDataApi,
  deleteDocumentApi,
  downloadGeneratedFileBlob,
  exportDocumentApi,
  generateStudyApi,
  uploadDocumentApi,
} from "../api";
import type {
  ChatMessage,
  DocumentRecord,
  ModelEntry,
  NoticeState,
  PrivacySettings,
  ProjectItem,
  SettingsTab,
  SkillItem,
} from "../types";
import { getModelDisplayStatus } from "../utils/modelStatus";
import { ApplyCodeModal } from "./ApplyCodeModal";
import { MarkdownMessage } from "./MarkdownMessage";
import { ModelPicker } from "./ModelPicker";
import { ProviderIcon } from "./ProviderIcon";

type ChatWorkspaceProps = {
  messages: ChatMessage[];
  loading: boolean;
  message: string;
  onChangeMessage: (value: string) => void;
  onSend: (overrideText?: string) => void;
  onStopGeneration: () => void;
  onEditAndResend: (messageId: string, newContent: string) => void;
  onRegenerate: (assistantMessageId: string) => void;
  onSaveToMemory: (content: string) => void;
  provider: string;
  providers: string[];
  modelId: string;
  models: ModelEntry[];
  privacy: PrivacySettings;
  providersLoading: boolean;
  onSelectModel: (provider: string, modelId: string) => void;
  onOpenSettings: (tab: SettingsTab) => void;
  projects: ProjectItem[];
  activeProject: ProjectItem | null;
  activeMemoryCount: number;
  onSelectProject: (projectId: string | null) => void;
  onNewProject: () => void;
  onOpenFilesDrawer: () => void;
  onEditProject: () => void;
  skills?: SkillItem[];
  activeSkillIds?: string[];
  onToggleSkillId?: (skillId: string) => void;
  documents: DocumentRecord[];
  attachedDocIds: string[];
  onToggleAttachDoc: (docId: string) => void;
  attachedWorkspaceFiles: string[];
  onDetachWorkspaceFile: (relPath: string) => void;
  onRefreshWorkspace: () => Promise<void>;
  onNotice: (n: NoticeState) => void;
  failoverBanner: string | null;
  onDismissFailoverBanner: () => void;
  notice: NoticeState;
  onDismissNotice: () => void;
};

const STARTER_PROMPTS = [
  "Analyze this project's architecture",
  "Summarize our approved shared memories",
  "Review attached code or notes for bugs",
  "Generate a reviewer or flashcards from a document",
];

const STUDY_MODES = [
  { id: "reviewer", label: "Comprehensive Reviewer" },
  { id: "summary", label: "Chapter Summary" },
  { id: "topic_notes", label: "Topic Notes" },
  { id: "flashcards", label: "Flashcards" },
  { id: "mcq", label: "Multiple Choice" },
  { id: "identification", label: "Identification" },
  { id: "enumeration", label: "Enumeration" },
  { id: "true_false", label: "True or False" },
  { id: "practice_exam", label: "Practice Exam" },
];

const EXPORT_FORMATS = ["pdf", "docx", "xlsx", "csv", "pptx", "md", "txt"] as const;

function formatMessageTime(iso?: string | null): string | null {
  if (!iso) return null;
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return null;
  return date.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
}

export function ChatWorkspace({
  messages,
  loading,
  message,
  onChangeMessage,
  onSend,
  onStopGeneration,
  onEditAndResend,
  onRegenerate,
  onSaveToMemory,
  provider,
  providers,
  modelId,
  models,
  privacy,
  providersLoading,
  onSelectModel,
  onOpenSettings,
  projects,
  activeProject,
  activeMemoryCount,
  onSelectProject,
  onNewProject,
  onOpenFilesDrawer,
  onEditProject,
  skills = [],
  activeSkillIds = [],
  onToggleSkillId,
  documents,
  attachedDocIds,
  onToggleAttachDoc,
  attachedWorkspaceFiles,
  onDetachWorkspaceFile,
  onRefreshWorkspace,
  onNotice,
  failoverBanner,
  onDismissFailoverBanner,
  notice,
  onDismissNotice,
}: ChatWorkspaceProps) {
  const endRef = useRef<HTMLDivElement>(null);
  const attachMenuRef = useRef<HTMLDivElement>(null);
  const projectMenuRef = useRef<HTMLDivElement>(null);
  const skillMenuRef = useRef<HTMLDivElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [editingMsgId, setEditingMsgId] = useState<string | null>(null);
  const [editingDraft, setEditingDraft] = useState("");
  const [attachMenuOpen, setAttachMenuOpen] = useState(false);
  const [projectMenuOpen, setProjectMenuOpen] = useState(false);
  const [skillMenuOpen, setSkillMenuOpen] = useState(false);
  const [projectMenuQuery, setProjectMenuQuery] = useState("");
  const [confidentialUpload, setConfidentialUpload] = useState(false);
  const [uploading, setUploading] = useState(false);

  const [inspectedDocId, setInspectedDocId] = useState<string | null>(null);
  const [studyMode, setStudyMode] = useState("reviewer");
  const [docWorking, setDocWorking] = useState(false);
  const [studyContent, setStudyContent] = useState("");
  const [studyTitle, setStudyTitle] = useState("");
  const [structuredItems, setStructuredItems] = useState<Array<Record<string, unknown>>>([]);
  const [dataSummary, setDataSummary] = useState<string | null>(null);
  const [pendingCodeApply, setPendingCodeApply] = useState<{
    code: string;
    pathHint: string;
    language: string;
  } | null>(null);

  useEffect(() => {
    const prefersReducedMotion =
      typeof window !== "undefined" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches;

    endRef.current?.scrollIntoView({
      behavior: prefersReducedMotion ? "auto" : "smooth",
      block: "end",
    });
  }, [messages.length, loading]);

  useEffect(() => {
    if (!attachMenuOpen && !projectMenuOpen && !skillMenuOpen) return;
    function onOutside(e: MouseEvent) {
      if (attachMenuOpen && attachMenuRef.current && !attachMenuRef.current.contains(e.target as Node)) {
        setAttachMenuOpen(false);
      }
      if (projectMenuOpen && projectMenuRef.current && !projectMenuRef.current.contains(e.target as Node)) {
        setProjectMenuOpen(false);
      }
      if (skillMenuOpen && skillMenuRef.current && !skillMenuRef.current.contains(e.target as Node)) {
        setSkillMenuOpen(false);
      }
    }
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") {
        setAttachMenuOpen(false);
        setProjectMenuOpen(false);
        setSkillMenuOpen(false);
      }
    }
    document.addEventListener("mousedown", onOutside);
    window.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onOutside);
      window.removeEventListener("keydown", onKey);
    };
  }, [attachMenuOpen, projectMenuOpen, skillMenuOpen]);

  const isAutoMode = provider === "auto" || modelId === "auto";
  const selectedModel = isAutoMode
    ? undefined
    : models.find((m) => m.model_id === modelId) || models[0];
  const selectedStatus = getModelDisplayStatus(selectedModel, privacy);
  const hasAnySendable = models.some((m) => getModelDisplayStatus(m, privacy).sendable);
  const modelNeedsSetup = isAutoMode
    ? !providersLoading && models.length > 0 && !hasAnySendable
    : Boolean(selectedModel && !selectedStatus.sendable);

  const attachedDocs = documents.filter((d) => attachedDocIds.includes(d.id));
  const inspectedDoc = documents.find((d) => d.id === inspectedDocId) || null;
  const lastAssistantId = [...messages].reverse().find((m) => m.role === "assistant")?.id || null;

  async function handleCopy(id: string, text: string) {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedId(id);
      window.setTimeout(() => setCopiedId((prev) => (prev === id ? null : prev)), 1500);
    } catch {
      // Ignore clipboard failures.
    }
  }

  async function handleFileUpload(event: React.ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;

    setUploading(true);
    setAttachMenuOpen(false);
    try {
      const uploaded = await uploadDocumentApi(file, confidentialUpload, activeProject?.id || null);
      await onRefreshWorkspace();
      onToggleAttachDoc(uploaded.id);
      setInspectedDocId(uploaded.id);
      setStudyTitle(`${uploaded.filename} — Reviewer`);
      setStudyContent(uploaded.extracted_text);
      setDataSummary(null);
      onNotice({ tone: "success", text: `Attached and parsed ${uploaded.filename}.` });
    } catch (err) {
      onNotice({ tone: "error", text: err instanceof Error ? err.message : "Upload failed." });
    } finally {
      setUploading(false);
    }
  }

  async function handleGenerateStudy(doc: DocumentRecord) {
    setDocWorking(true);
    try {
      const res = await generateStudyApi(doc.id, {
        mode: studyMode,
        use_ai: false,
      });
      setStudyTitle(res.title);
      setStudyContent(res.markdown);
      setStructuredItems(res.structured_items || []);
      onNotice({
        tone: "success",
        text: `Generated ${studyMode.replace("_", " ")} from ${doc.filename}.`,
      });
    } catch (err) {
      onNotice({ tone: "error", text: err instanceof Error ? err.message : "Generation failed." });
    } finally {
      setDocWorking(false);
    }
  }

  async function handleAnalyzeDoc(doc: DocumentRecord) {
    setDocWorking(true);
    try {
      const res = await analyzeDocumentDataApi(doc.id);
      const count = Number(res.table_count ?? 0);
      setDataSummary(
        count > 0
          ? `Found ${count} table(s): ${JSON.stringify(res.summaries || res, null, 2)}`
          : "No structured spreadsheet tables detected in this file."
      );
    } catch (err) {
      onNotice({ tone: "error", text: err instanceof Error ? err.message : "Analysis failed." });
    } finally {
      setDocWorking(false);
    }
  }

  async function handleExportDoc(doc: DocumentRecord, fmt: (typeof EXPORT_FORMATS)[number]) {
    const textToExport = (studyContent || doc.extracted_text).trim();
    if (!textToExport) {
      onNotice({ tone: "error", text: "No text available to export." });
      return;
    }
    setDocWorking(true);
    try {
      const saved = await exportDocumentApi(doc.id, {
        format: fmt,
        title: studyTitle.trim() || doc.filename,
        content: textToExport,
        structured_data: structuredItems,
      });
      await downloadGeneratedFileBlob(saved.download_url, `${saved.title}.${saved.format}`);
      onNotice({ tone: "success", text: `Exported ${fmt.toUpperCase()} file.` });
    } catch (err) {
      onNotice({ tone: "error", text: err instanceof Error ? err.message : "Export failed." });
    } finally {
      setDocWorking(false);
    }
  }

  const noProviders = !providersLoading && providers.length === 0;

  return (
    <div className="chat-workspace">
      <div className="chat-scroll-region">
        <div className="chat-container">
          {activeProject && (
            <div className="chat-context-bar">
              <span className="chat-context-pill">
                <strong>{activeProject.name}</strong>
                <span className="chat-context-dot" aria-hidden="true">·</span>
                <span>{activeMemoryCount} project memories</span>
                {activeProject.instructions.trim() && (
                  <>
                    <span className="chat-context-dot" aria-hidden="true">·</span>
                    <span>Custom instructions active</span>
                  </>
                )}
              </span>
            </div>
          )}

          {failoverBanner && (
            <div className="notice-banner info failover-banner" role="status" aria-live="polite">
              <span>{failoverBanner}</span>
              <button
                type="button"
                className="notice-dismiss"
                aria-label="Dismiss failover notification"
                onClick={onDismissFailoverBanner}
              >
                <X size={14} aria-hidden="true" />
              </button>
            </div>
          )}

          {(modelNeedsSetup && (selectedModel || isAutoMode)) && (
            <div className="setup-callout" role="status">
              <div className="setup-callout-copy">
                <AlertCircle size={16} aria-hidden="true" />
                <div>
                  <strong>
                    {isAutoMode
                      ? "QORVEX Auto has no ready model yet"
                      : `${selectedModel?.display_name} is not ready to send`}
                  </strong>
                  <p>
                    {isAutoMode
                      ? "Configure Gemini, FreeLLMAPI, OpenAI, or Anthropic (or enable free-tier access) in Settings."
                      : selectedModel?.status_reason}
                  </p>
                </div>
              </div>
              <div className="setup-callout-actions">
                <button
                  type="button"
                  className="secondary-btn compact"
                  onClick={() => onOpenSettings("keys")}
                >
                  {selectedModel?.access_status === "PAID_CONFIGURED"
                    ? "Authorize Paid Requests"
                    : selectedModel?.access_status === "UNVERIFIED"
                      ? "Enable Free-Tier Access"
                      : "Configure & Verify Key"}
                </button>
              </div>
            </div>
          )}

          {messages.length === 0 ? (
            <div className="empty-state">
              <div className="empty-badge" aria-hidden="true">
                <Terminal size={20} />
              </div>
              <h2 className="empty-title">
                {activeProject ? activeProject.name : "How can I help today?"}
              </h2>
              <p className="empty-subtitle">
                {activeProject?.workspace_path
                  ? `Connected to ${activeProject.workspace_path}. Chats stay isolated to this project while approved memories sync across OpenAI, Claude, and Gemini.`
                  : "Start a conversation or switch models anytime without losing history or approved shared memory."}
              </p>

              {noProviders && (
                <div className="inline-callout" role="status">
                  <AlertCircle size={15} aria-hidden="true" />
                  <span>No active providers returned by backend.</span>
                </div>
              )}

              <div className="starter-grid">
                {STARTER_PROMPTS.map((prompt) => (
                  <button
                    key={prompt}
                    type="button"
                    className="starter-card"
                    onClick={() => onChangeMessage(prompt)}
                  >
                    <span>{prompt}</span>
                  </button>
                ))}
              </div>
            </div>
          ) : (
            <div className="message-stream" aria-label="Conversation messages">
              {messages.map((item) => {
                const isUser = item.role === "user";
                const isEditing = isUser && editingMsgId === item.id;
                const timeLabel = formatMessageTime(item.created_at);

                if (isUser) {
                  return (
                    <article key={item.id} className="message-entry user">
                      {isEditing ? (
                        <div className="user-edit-box">
                          <textarea
                            rows={3}
                            aria-label="Edit message"
                            value={editingDraft}
                            onChange={(e) => setEditingDraft(e.target.value)}
                          />
                          <div className="user-edit-actions">
                            <button
                              type="button"
                              className="secondary-btn compact"
                              onClick={() => {
                                setEditingMsgId(null);
                                setEditingDraft("");
                              }}
                            >
                              Cancel
                            </button>
                            <button
                              type="button"
                              className="send-btn compact"
                              disabled={!editingDraft.trim() || loading}
                              onClick={() => {
                                const trimmed = editingDraft.trim();
                                setEditingMsgId(null);
                                setEditingDraft("");
                                onEditAndResend(item.id, trimmed);
                              }}
                            >
                              Save & Resend
                            </button>
                          </div>
                        </div>
                      ) : (
                        <>
                          <div className="user-bubble">{item.content}</div>
                          <div className="bubble-meta-row">
                            {timeLabel && <span className="msg-time">{timeLabel}</span>}
                            <button
                              type="button"
                              className="row-action-btn"
                              aria-label="Copy message"
                              onClick={() => void handleCopy(item.id, item.content)}
                            >
                              {copiedId === item.id ? (
                                <Check size={12} aria-hidden="true" />
                              ) : (
                                <Copy size={12} aria-hidden="true" />
                              )}
                            </button>
                            <button
                              type="button"
                              className="row-action-btn"
                              aria-label="Edit and resend"
                              disabled={loading || item.id.startsWith("temp-")}
                              onClick={() => {
                                setEditingMsgId(item.id);
                                setEditingDraft(item.content);
                              }}
                            >
                              <Pencil size={12} aria-hidden="true" />
                            </button>
                          </div>
                        </>
                      )}
                    </article>
                  );
                }

                const respProvider = item.provider || provider || "assistant";

                return (
                  <article key={item.id} className="message-entry assistant">
                    <div className="assistant-row">
                      <ProviderIcon
                        provider={respProvider}
                        modelId={item.model_id ?? undefined}
                        routedVia={item.routed_via ?? undefined}
                      />
                      <div className="assistant-content-col">
                        <div className="message-body">
                          {item.content ? (
                            <MarkdownMessage
                              content={item.content}
                              canApplyToProject={Boolean(activeProject?.workspace_path)}
                              onReviewApplyCode={(code, pathHint, language) =>
                                setPendingCodeApply({ code, pathHint, language })
                              }
                            />
                          ) : item.stopped ? (
                            <span className="muted-copy">
                              Generation stopped before output was produced.
                            </span>
                          ) : (
                            <span className="thinking-inline">Generating…</span>
                          )}
                        </div>

                        {item.stopped && item.content && (
                          <div className="stopped-row">
                            <span className="stopped-badge">Generation stopped</span>
                          </div>
                        )}

                        {item.content && (
                          <div className="assistant-actions">
                            <button
                              type="button"
                              className="msg-action-pill"
                              aria-label="Copy response"
                              onClick={() => void handleCopy(item.id, item.content)}
                            >
                              {copiedId === item.id ? (
                                <>
                                  <Check size={12} aria-hidden="true" />
                                  <span>Copied</span>
                                </>
                              ) : (
                                <>
                                  <Copy size={12} aria-hidden="true" />
                                  <span>Copy</span>
                                </>
                              )}
                            </button>
                            {item.id === lastAssistantId && !item.id.startsWith("temp-") && (
                              <button
                                type="button"
                                className="msg-action-pill"
                                disabled={loading}
                                onClick={() => onRegenerate(item.id)}
                              >
                                <RotateCcw size={12} aria-hidden="true" />
                                <span>Regenerate</span>
                              </button>
                            )}
                            <button
                              type="button"
                              className="msg-action-pill"
                              title="Save to project memory"
                              aria-label="Save to project memory"
                              onClick={() => onSaveToMemory(item.content)}
                            >
                              <BookmarkPlus size={12} aria-hidden="true" />
                              <span>Save memory</span>
                            </button>
                            {timeLabel && <span className="msg-time msg-time-inline">{timeLabel}</span>}
                          </div>
                        )}
                      </div>
                    </div>
                  </article>
                );
              })}

              {loading && !messages.some((m) => m.id.startsWith("temp-assistant-")) && (
                <article className="message-entry assistant" aria-live="polite">
                  <div className="assistant-row">
                    <ProviderIcon provider={provider || "assistant"} />
                    <div className="assistant-content-col">
                      <div className="thinking-state">Generating response…</div>
                    </div>
                  </div>
                </article>
              )}
            </div>
          )}

          <div ref={endRef} />
        </div>
      </div>

      <div className="composer-dock">
        <div className="composer-inner">
          {notice && (
            <div className={`notice-banner ${notice.tone}`} role="status" aria-live="polite">
              <span>{notice.text}</span>
              <button
                type="button"
                className="notice-dismiss"
                aria-label="Dismiss notice"
                onClick={onDismissNotice}
              >
                <X size={14} aria-hidden="true" />
              </button>
            </div>
          )}

          {inspectedDoc && (
            <div className="doc-tools-card">
              <div className="doc-tools-header">
                <div className="doc-tools-title">
                  <FileText size={14} aria-hidden="true" />
                  <strong>{inspectedDoc.filename}</strong>
                  <span className="mono-badge">{inspectedDoc.status}</span>
                </div>
                <button
                  type="button"
                  className="row-action-btn"
                  aria-label="Close document tools"
                  onClick={() => setInspectedDocId(null)}
                >
                  <X size={14} aria-hidden="true" />
                </button>
              </div>

              <div className="study-toolbar">
                <select
                  aria-label="Study output format"
                  className="dark-select"
                  value={studyMode}
                  onChange={(e) => setStudyMode(e.target.value)}
                >
                  {STUDY_MODES.map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.label}
                    </option>
                  ))}
                </select>
                <button
                  type="button"
                  className="secondary-btn compact"
                  disabled={docWorking}
                  onClick={() => void handleGenerateStudy(inspectedDoc)}
                >
                  Generate Study Material
                </button>
                <button
                  type="button"
                  className="secondary-btn compact"
                  disabled={docWorking}
                  onClick={() => void handleAnalyzeDoc(inspectedDoc)}
                >
                  Analyze Tables
                </button>
                <button
                  type="button"
                  className="row-action-btn danger"
                  aria-label={`Delete ${inspectedDoc.filename}`}
                  title="Delete uploaded file"
                  onClick={() => {
                    void deleteDocumentApi(inspectedDoc.id).then(onRefreshWorkspace);
                    setInspectedDocId(null);
                  }}
                >
                  <X size={13} aria-hidden="true" />
                </button>
              </div>

              {dataSummary && <pre className="code-preview">{dataSummary}</pre>}

              {(studyContent || inspectedDoc.extracted_text) && (
                <textarea
                  rows={4}
                  className="doc-editor"
                  aria-label="Editable document or study output"
                  value={studyContent || inspectedDoc.extracted_text}
                  onChange={(e) => setStudyContent(e.target.value)}
                />
              )}

              <div className="export-bar">
                <span className="muted-copy">Export:</span>
                {EXPORT_FORMATS.map((fmt) => (
                  <button
                    key={fmt}
                    type="button"
                    className="secondary-btn compact"
                    disabled={docWorking}
                    onClick={() => void handleExportDoc(inspectedDoc, fmt)}
                  >
                    {fmt.toUpperCase()}
                  </button>
                ))}
              </div>
            </div>
          )}

          <div className="composer-box">
            <div className="composer-context-bar">
              <button
                type="button"
                className="context-pill-btn"
                title={
                  activeProject?.workspace_path
                    ? `Local workspace: ${activeProject.workspace_path}`
                    : "Link or open project workspace on this computer"
                }
                onClick={() => {
                  if (activeProject?.workspace_path) {
                    onOpenFilesDrawer();
                  } else if (activeProject) {
                    onEditProject();
                  } else {
                    setProjectMenuOpen((prev) => !prev);
                  }
                }}
              >
                <Monitor size={13} aria-hidden="true" />
                <span>This Computer</span>
              </button>

              <div className="project-selector-wrap" ref={projectMenuRef}>
                <button
                  type="button"
                  className={`context-pill-btn ${activeProject ? "is-active" : ""}`}
                  aria-haspopup="listbox"
                  aria-expanded={projectMenuOpen}
                  onClick={() => setProjectMenuOpen((prev) => !prev)}
                >
                  <Folder size={13} aria-hidden="true" />
                  <span className="truncate-text">
                    {activeProject ? activeProject.name : "Global Chat"}
                  </span>
                  <ChevronDown size={12} aria-hidden="true" />
                </button>

                {projectMenuOpen && (
                  <div className="project-popover" role="listbox" aria-label="Select active project">
                    {projects.length > 5 && (
                      <div className="project-popover-search">
                        <input
                          type="search"
                          placeholder="Filter projects…"
                          value={projectMenuQuery}
                          onChange={(e) => setProjectMenuQuery(e.target.value)}
                        />
                      </div>
                    )}
                    <div className="project-popover-list">
                      <button
                        type="button"
                        role="option"
                        aria-selected={activeProject === null}
                        className={`project-popover-item ${activeProject === null ? "selected" : ""}`}
                        onClick={() => {
                          setProjectMenuOpen(false);
                          onSelectProject(null);
                        }}
                      >
                        <div className="project-popover-meta">
                          <strong>Global Chat</strong>
                          <span className="muted-copy">No active project folder</span>
                        </div>
                        {activeProject === null && <Check size={13} aria-hidden="true" />}
                      </button>

                      {projects
                        .filter((p) => {
                          const pq = projectMenuQuery.trim().toLowerCase();
                          if (!pq) return true;
                          return (
                            p.name.toLowerCase().includes(pq) ||
                            (p.workspace_path || "").toLowerCase().includes(pq)
                          );
                        })
                        .map((proj) => {
                          const isSelected = activeProject?.id === proj.id;
                          return (
                            <button
                              key={proj.id}
                              type="button"
                              role="option"
                              aria-selected={isSelected}
                              className={`project-popover-item ${isSelected ? "selected" : ""}`}
                              onClick={() => {
                                setProjectMenuOpen(false);
                                onSelectProject(proj.id);
                              }}
                            >
                              <div className="project-popover-meta">
                                <strong>{proj.name}</strong>
                                {proj.workspace_path && (
                                  <span className="muted-copy mono truncate-text">
                                    {proj.workspace_path}
                                  </span>
                                )}
                              </div>
                              {isSelected && <Check size={13} aria-hidden="true" />}
                            </button>
                          );
                        })}
                    </div>

                    <div className="project-popover-footer">
                      <button
                        type="button"
                        className="picker-config-link"
                        onClick={() => {
                          setProjectMenuOpen(false);
                          onNewProject();
                        }}
                      >
                        <FolderPlus size={13} aria-hidden="true" />
                        <span>Add Project…</span>
                      </button>
                    </div>
                  </div>
                )}
              </div>

              {skills.some((s) => s.enabled && (s.scope === "global" || s.project_id === activeProject?.id)) &&
                onToggleSkillId && (
                  <div className="project-selector-wrap" ref={skillMenuRef}>
                    <button
                      type="button"
                      className={`context-pill-btn ${activeSkillIds.length > 0 ? "is-active" : ""}`}
                      aria-expanded={skillMenuOpen}
                      onClick={() => setSkillMenuOpen((prev) => !prev)}
                    >
                      <Wand2 size={13} aria-hidden="true" />
                      <span>
                        {activeSkillIds.length > 0
                          ? `Skills (${activeSkillIds.length})`
                          : "Skills (Auto)"}
                      </span>
                      <ChevronDown size={12} aria-hidden="true" />
                    </button>

                    {skillMenuOpen && (
                      <div className="project-popover" role="menu" aria-label="Activate skills for message">
                        <div className="project-popover-list">
                          {skills
                            .filter(
                              (s) =>
                                s.enabled &&
                                (s.scope === "global" || s.project_id === activeProject?.id)
                            )
                            .map((skl) => {
                              const active = activeSkillIds.includes(skl.id);
                              return (
                                <button
                                  key={skl.id}
                                  type="button"
                                  className={`project-popover-item ${active ? "selected" : ""}`}
                                  onClick={() => onToggleSkillId(skl.id)}
                                >
                                  <div className="project-popover-meta">
                                    <strong>{skl.name}</strong>
                                    <span className="muted-copy truncate-text">
                                      {skl.description}
                                    </span>
                                  </div>
                                  {active && <Check size={13} aria-hidden="true" />}
                                </button>
                              );
                            })}
                        </div>
                      </div>
                    )}
                  </div>
                )}
            </div>

            {(attachedDocs.length > 0 || attachedWorkspaceFiles.length > 0) && (
              <div className="attachment-strip" aria-label="Attached context files">
                {attachedDocs.map((doc) => (
                  <div key={doc.id} className="attachment-chip">
                    <button
                      type="button"
                      className="attachment-chip-btn"
                      onClick={() => {
                        setInspectedDocId((curr) => (curr === doc.id ? null : doc.id));
                        setStudyTitle(`${doc.filename} — Reviewer`);
                        setStudyContent(doc.extracted_text);
                      }}
                    >
                      <FileText size={12} aria-hidden="true" />
                      <span className="truncate-text">{doc.filename}</span>
                    </button>
                    <button
                      type="button"
                      className="attachment-chip-remove"
                      aria-label={`Detach ${doc.filename}`}
                      onClick={() => onToggleAttachDoc(doc.id)}
                    >
                      <X size={12} aria-hidden="true" />
                    </button>
                  </div>
                ))}

                {attachedWorkspaceFiles.map((relPath) => (
                  <div key={relPath} className="attachment-chip code">
                    <span className="attachment-chip-label mono">
                      <FileCode size={12} aria-hidden="true" />
                      <span className="truncate-text">{relPath}</span>
                    </span>
                    <button
                      type="button"
                      className="attachment-chip-remove"
                      aria-label={`Detach ${relPath}`}
                      onClick={() => onDetachWorkspaceFile(relPath)}
                    >
                      <X size={12} aria-hidden="true" />
                    </button>
                  </div>
                ))}
              </div>
            )}

            <label htmlFor="chat-composer" className="sr-only">
              Message
            </label>
            <textarea
              id="chat-composer"
              name="message"
              autoComplete="off"
              rows={2}
              placeholder={
                activeProject
                  ? `Message ${activeProject.name}…`
                  : "Describe a task or ask a question…"
              }
              value={message}
              disabled={loading}
              onChange={(e) => onChangeMessage(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  onSend();
                }
              }}
            />

            <div className="composer-bar">
              <div className="composer-controls">
                <div className="attach-wrap" ref={attachMenuRef}>
                  <input
                    ref={fileInputRef}
                    type="file"
                    className="sr-only"
                    disabled={uploading}
                    onChange={(e) => void handleFileUpload(e)}
                  />
                  <button
                    type="button"
                    className="icon-button attach-plus-btn"
                    aria-label="Attach document or code file"
                    aria-expanded={attachMenuOpen}
                    disabled={uploading}
                    onClick={() => setAttachMenuOpen((prev) => !prev)}
                  >
                    <Plus size={16} aria-hidden="true" />
                  </button>

                  {attachMenuOpen && (
                    <div className="attach-popover" role="menu">
                      <button
                        type="button"
                        role="menuitem"
                        className="attach-menu-item"
                        onClick={() => fileInputRef.current?.click()}
                      >
                        <Upload size={14} aria-hidden="true" />
                        <span>{uploading ? "Uploading…" : "Upload Document (PDF, DOCX, XLSX, MD…)"}</span>
                      </button>

                      <label className="attach-menu-toggle">
                        <input
                          type="checkbox"
                          checked={confidentialUpload}
                          onChange={(e) => setConfidentialUpload(e.target.checked)}
                        />
                        <span>Mark next upload confidential</span>
                      </label>

                      {activeProject && (
                        <button
                          type="button"
                          role="menuitem"
                          className="attach-menu-item"
                          onClick={() => {
                            setAttachMenuOpen(false);
                            if (activeProject.workspace_path) {
                              onOpenFilesDrawer();
                            } else {
                              onEditProject();
                            }
                          }}
                        >
                          <FolderOpen size={14} aria-hidden="true" />
                          <span>
                            {activeProject.workspace_path
                              ? "Browse & Attach Project Code Files"
                              : "Link Project Folder to Edit Code…"}
                          </span>
                        </button>
                      )}

                      {documents.length > 0 && (
                        <div className="attach-recent-group">
                          <div className="picker-group-label">Library Documents</div>
                          {documents.slice(0, 6).map((doc) => {
                            const selected = attachedDocIds.includes(doc.id);
                            return (
                              <button
                                key={doc.id}
                                type="button"
                                className={`attach-menu-item ${selected ? "selected" : ""}`}
                                onClick={() => onToggleAttachDoc(doc.id)}
                              >
                                <FileText size={13} aria-hidden="true" />
                                <span className="truncate-text">{doc.filename}</span>
                                {selected && <Check size={13} aria-hidden="true" />}
                              </button>
                            );
                          })}
                        </div>
                      )}
                    </div>
                  )}
                </div>

                <ModelPicker
                  provider={provider}
                  modelId={modelId}
                  models={models}
                  privacy={privacy}
                  disabled={loading}
                  loading={providersLoading}
                  onSelect={onSelectModel}
                  onOpenSettings={onOpenSettings}
                />
              </div>

              {loading ? (
                <button
                  type="button"
                  className="stop-btn"
                  aria-label="Stop generation"
                  onClick={onStopGeneration}
                >
                  <Square size={12} aria-hidden="true" />
                  <span>Stop</span>
                </button>
              ) : (
                <button
                  type="button"
                  className="send-btn"
                  disabled={!message.trim() || !provider}
                  onClick={() => onSend()}
                >
                  <Send size={14} aria-hidden="true" />
                  <span>Send</span>
                </button>
              )}
            </div>
          </div>
        </div>
      </div>

      {pendingCodeApply && activeProject?.workspace_path && (
        <ApplyCodeModal
          project={activeProject}
          code={pendingCodeApply.code}
          pathHint={pendingCodeApply.pathHint}
          language={pendingCodeApply.language}
          onClose={() => setPendingCodeApply(null)}
          onApplied={onRefreshWorkspace}
          onNotice={onNotice}
        />
      )}
    </div>
  );
}
