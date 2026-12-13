import { useCallback, useEffect, useRef, useState } from "react";
import { FolderCode, Menu, PanelRightClose, PanelRightOpen, X } from "lucide-react";
import {
  API_URL,
  cancelChatStreamApi,
  createMemoryApi,
  deleteConversationApi,
  fetchCatalog,
  fetchConnectorsApi,
  fetchConversationDetail,
  fetchConversations,
  fetchDocuments,
  fetchFailoverEvents,
  fetchFailoverSettings,
  fetchMe,
  fetchMemories,
  fetchPluginsApi,
  fetchPrivacySettings,
  fetchProjects,
  fetchProviders,
  fetchReadiness,
  fetchSkillsApi,
  fetchUsage,
  fetchVaultNotes,
  getStoredToken,
  logoutAccount,
  openProjectApi,
  setStoredToken,
  streamChatMessage,
  truncateConversationApi,
  updateConversationApi,
} from "./api";
import { AuthView } from "./components/AuthView";
import { ChatWorkspace } from "./components/ChatWorkspace";
import { ConnectorsView } from "./components/ConnectorsView";
import { InspectorPanel } from "./components/InspectorPanel";
import { KnowledgeView } from "./components/KnowledgeView";
import { PluginsView } from "./components/PluginsView";
import { ProjectModal } from "./components/ProjectModal";
import { ProjectsView } from "./components/ProjectsView";
import { SettingsView } from "./components/SettingsView";
import { Sidebar } from "./components/Sidebar";
import { SkillsView } from "./components/SkillsView";
import { WorkspaceFilesPanel } from "./components/WorkspaceFilesPanel";
import type {
  ApiStatus,
  AuthUser,
  ChatMessage,
  ConnectorItem,
  Conversation,
  DocumentRecord,
  FailoverEvent,
  FailoverSettings,
  MemoryItem,
  ModelEntry,
  NavSection,
  NoticeState,
  PluginItem,
  PrivacySettings,
  ProjectItem,
  ProviderDef,
  ReadinessInfo,
  SettingsTab,
  SkillItem,
  UsageSummary,
  VaultNoteSummary,
} from "./types";
import "./App.css";

const SECTION_LABELS: Record<NavSection, string> = {
  chat: "Chat",
  projects: "Projects",
  knowledge: "Memory",
  skills: "Skills",
  plugins: "Plugins",
  connectors: "Connectors",
  models: "Models & Providers",
  settings: "Settings",
};

const DEFAULT_FAILOVER: FailoverSettings = {
  enabled: true,
  allow_cross_provider: true,
  allow_paid_fallback: false,
  preferred_providers: ["gemini", "openai", "anthropic"],
  preferred_models: [],
  min_capabilities: [],
  max_transient_retries: 2,
};

const DEFAULT_PRIVACY: PrivacySettings = {
  allow_paid_requests: false,
  allow_unverified_free: false,
  send_vault_context: true,
};

const EMPTY_USAGE: UsageSummary = {
  total_requests: 0,
  total_input_tokens: 0,
  total_output_tokens: 0,
  records: [],
};

function App() {
  const [authChecking, setAuthChecking] = useState(true);
  const [user, setUser] = useState<AuthUser | null>(null);

  const [provider, setProvider] = useState("gemini");
  const [modelId, setModelId] = useState("gemini-3.8-flash");
  const [providers, setProviders] = useState<string[]>([]);
  const [providerDefs, setProviderDefs] = useState<ProviderDef[]>([]);
  const [models, setModels] = useState<ModelEntry[]>([]);
  const [providersLoading, setProvidersLoading] = useState(true);
  const [apiStatus, setApiStatus] = useState<ApiStatus>("Checking");
  const [readiness, setReadiness] = useState<ReadinessInfo | null>(null);

  const [activeNav, setActiveNav] = useState<NavSection>("chat");
  const [settingsTab, setSettingsTab] = useState<SettingsTab>("keys");
  const [inspectorOpen, setInspectorOpen] = useState(false);
  const [filesPanelOpen, setFilesPanelOpen] = useState(
    () => (typeof window !== "undefined" ? window.innerWidth > 1040 : true)
  );
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);

  const [message, setMessage] = useState("");
  const [notice, setNotice] = useState<NoticeState>(null);
  const [failoverBanner, setFailoverBanner] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [loading, setLoading] = useState(false);

  const activeStreamIdRef = useRef<string | null>(null);
  const abortControllerRef = useRef<AbortController | null>(null);
  const userStoppedRef = useRef(false);

  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [activeConversationId, setActiveConversationId] = useState<string | null>(null);
  const [conversationsLoading, setConversationsLoading] = useState(false);
  const [openingConversationId, setOpeningConversationId] = useState<string | null>(null);
  const [searchQuery, setSearchQuery] = useState("");
  const [showArchived, setShowArchived] = useState(false);

  const [projects, setProjects] = useState<ProjectItem[]>([]);
  const [activeProjectId, setActiveProjectId] = useState<string | null>(null);
  const [projectModalOpen, setProjectModalOpen] = useState(false);
  const [editingProject, setEditingProject] = useState<ProjectItem | null>(null);

  const [memories, setMemories] = useState<MemoryItem[]>([]);
  const [vaultNotes, setVaultNotes] = useState<VaultNoteSummary[]>([]);
  const [documents, setDocuments] = useState<DocumentRecord[]>([]);
  const [skills, setSkills] = useState<SkillItem[]>([]);
  const [plugins, setPlugins] = useState<PluginItem[]>([]);
  const [connectors, setConnectors] = useState<ConnectorItem[]>([]);
  const [activeSkillIds, setActiveSkillIds] = useState<string[]>([]);
  const [attachedDocIds, setAttachedDocIds] = useState<string[]>([]);
  const [attachedWorkspaceFiles, setAttachedWorkspaceFiles] = useState<string[]>([]);

  const [failover, setFailover] = useState<FailoverSettings>(DEFAULT_FAILOVER);
  const [privacy, setPrivacy] = useState<PrivacySettings>(DEFAULT_PRIVACY);
  const [failoverEvents, setFailoverEvents] = useState<FailoverEvent[]>([]);
  const [usage, setUsage] = useState<UsageSummary>(EMPTY_USAGE);

  const refreshConversations = useCallback(
    async (
      queryText = searchQuery,
      archived = showArchived,
      projectScope: string | null = activeProjectId
    ): Promise<Conversation[]> => {
      setConversationsLoading(true);
      try {
        const saved = await fetchConversations(
          queryText,
          archived,
          projectScope,
          projectScope === null
        );
        setConversations(saved);
        return saved;
      } catch (error) {
        setNotice({
          tone: "error",
          text: error instanceof Error ? error.message : "Failed to load conversations.",
        });
        return [];
      } finally {
        setConversationsLoading(false);
      }
    },
    [searchQuery, showArchived, activeProjectId]
  );

  const loadWorkspaceData = useCallback(async () => {
    try {
      const [
        regProviders,
        catalogData,
        readyInfo,
        projList,
        memList,
        notesList,
        docList,
        foSettings,
        privSettings,
        foEvents,
        usageInfo,
        skillList,
        pluginList,
        connList,
      ] = await Promise.all([
        fetchProviders(),
        fetchCatalog(),
        fetchReadiness(),
        fetchProjects(),
        fetchMemories(),
        fetchVaultNotes(),
        fetchDocuments(),
        fetchFailoverSettings(),
        fetchPrivacySettings(),
        fetchFailoverEvents(),
        fetchUsage(),
        fetchSkillsApi(),
        fetchPluginsApi(),
        fetchConnectorsApi(),
      ]);

      setProviders(regProviders);
      setProviderDefs(catalogData.providers);
      setModels(catalogData.models);
      setReadiness(readyInfo);
      setProjects(projList);
      setMemories(memList);
      setVaultNotes(notesList);
      setDocuments(docList);
      setFailover(foSettings);
      setPrivacy(privSettings);
      setFailoverEvents(foEvents);
      setUsage(usageInfo);
      setSkills(skillList);
      setPlugins(pluginList);
      setConnectors(connList);
      setApiStatus("Online");

      if (regProviders.length > 0) {
        const defaultProv = regProviders.includes("gemini") ? "gemini" : regProviders[0];
        setProvider((curr) =>
          curr === "auto" || regProviders.includes(curr) ? curr : defaultProv
        );
        setModelId((curr) => {
          if (curr === "auto") return "auto";
          const currEntry = catalogData.models.find((m) => m.model_id === curr);
          if (currEntry && currEntry.dimensions?.model_exists !== false) {
            return curr;
          }
          const targetProv = currEntry?.provider || defaultProv;
          const provModels = catalogData.models.filter(
            (m) => m.provider === targetProv && m.dimensions?.model_exists !== false
          );
          const preferred =
            provModels.find((m) => m.model_id === "gemini-2.5-flash") ||
            provModels.find((m) => m.model_id === "gpt-5-mini") ||
            provModels.find((m) => m.model_id.includes("flash") && !m.model_id.includes("tts")) ||
            provModels[0] ||
            catalogData.models.find((m) => m.provider === targetProv);
          return preferred ? preferred.model_id : curr;
        });
      }
    } catch {
      setApiStatus("Offline");
      setNotice({
        tone: "error",
        text: `Cannot reach QORVEX backend at ${API_URL}. Start FastAPI to continue.`,
      });
    } finally {
      setProvidersLoading(false);
    }
  }, []);

  useEffect(() => {
    async function restoreSession() {
      const token = getStoredToken();
      if (!token) {
        setAuthChecking(false);
        setProvidersLoading(false);
        return;
      }
      try {
        const me = await fetchMe();
        setUser(me);
      } catch {
        setStoredToken(null);
        setUser(null);
      } finally {
        setAuthChecking(false);
      }
    }
    void restoreSession();
  }, []);

  useEffect(() => {
    if (!user) return;
    async function hydrateAuthenticatedWorkspace() {
      await loadWorkspaceData();
      const saved = await refreshConversations("", false, null);
      if (saved.length > 0) {
        setOpeningConversationId(saved[0].id);
        try {
          const detail = await fetchConversationDetail(saved[0].id);
          setActiveConversationId(detail.conversation.id);
          setMessages(detail.messages);
        } catch {
          // Keep empty state on transient detail fetch failure.
        } finally {
          setOpeningConversationId(null);
        }
      }
    }
    void hydrateAuthenticatedWorkspace();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [user]);

  useEffect(() => {
    if (!user) return;
    const handle = window.setTimeout(() => {
      void refreshConversations(searchQuery, showArchived, activeProjectId);
    }, 150);
    return () => window.clearTimeout(handle);
  }, [user, searchQuery, showArchived, activeProjectId, refreshConversations]);

  useEffect(() => {
    if (!mobileMenuOpen) return;
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        setMobileMenuOpen(false);
      }
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [mobileMenuOpen]);

  function handleSelectModel(nextProvider: string, nextModelId: string) {
    setProvider(nextProvider);
    setModelId(nextModelId);
  }

  function handleOpenSettings(tab: SettingsTab) {
    setSettingsTab(tab);
    setActiveNav(tab === "models" ? "models" : "settings");
  }

  function handleToggleSkillId(skillId: string) {
    setActiveSkillIds((prev) =>
      prev.includes(skillId) ? prev.filter((id) => id !== skillId) : [...prev, skillId]
    );
  }

  async function handleOpenProjectWorkspace(project: ProjectItem) {
    if (loading) return;
    await openProjectApi(project.id).catch(() => null);
    await handleSelectProject(project.id);
    if (project.workspace_path) {
      setFilesPanelOpen(true);
    }
    setActiveNav("chat");
  }

  async function handleSelectProject(nextProjectId: string | null) {
    if (loading) return;
    setActiveProjectId(nextProjectId);
    setActiveConversationId(null);
    setMessages([]);
    setAttachedWorkspaceFiles([]);
    setNotice(null);
    setFailoverBanner(null);

    const saved = await refreshConversations(searchQuery, showArchived, nextProjectId);
    if (saved.length > 0) {
      setOpeningConversationId(saved[0].id);
      try {
        const detail = await fetchConversationDetail(saved[0].id);
        setActiveConversationId(detail.conversation.id);
        setMessages(detail.messages);
      } catch {
        // Ignore detail fetch failure.
      } finally {
        setOpeningConversationId(null);
      }
    }
  }

  function handleToggleAttachDoc(docId: string) {
    setAttachedDocIds((prev) =>
      prev.includes(docId) ? prev.filter((id) => id !== docId) : [...prev, docId]
    );
  }

  function handleToggleAttachWorkspaceFile(relPath: string) {
    setAttachedWorkspaceFiles((prev) =>
      prev.includes(relPath) ? prev.filter((p) => p !== relPath) : [...prev, relPath]
    );
  }

  async function openConversation(conversationId: string) {
    if (loading) return;
    setOpeningConversationId(conversationId);
    setNotice(null);
    setFailoverBanner(null);

    try {
      const detail = await fetchConversationDetail(conversationId);
      setActiveConversationId(detail.conversation.id);
      setMessages(detail.messages);
      if (detail.conversation.active_provider) {
        setProvider(detail.conversation.active_provider);
      }
      if (detail.conversation.active_model) {
        setModelId(detail.conversation.active_model);
      }
      setActiveNav("chat");
      setMessage("");
    } catch (error) {
      setNotice({
        tone: "error",
        text: error instanceof Error ? error.message : "Failed to open conversation.",
      });
    } finally {
      setOpeningConversationId(null);
    }
  }

  function handleNewConversation() {
    if (loading) return;
    setActiveConversationId(null);
    setMessages([]);
    setMessage("");
    setNotice(null);
    setFailoverBanner(null);
    setActiveNav("chat");
  }

  async function handleRenameConversation(conversationId: string, title: string): Promise<boolean> {
    try {
      const updated = await updateConversationApi(conversationId, { title });
      setConversations((prev) =>
        prev.map((item) => (item.id === conversationId ? { ...item, ...updated } : item))
      );
      setNotice({ tone: "success", text: "Conversation renamed." });
      return true;
    } catch (error) {
      setNotice({
        tone: "error",
        text: error instanceof Error ? error.message : "Failed to rename conversation.",
      });
      return false;
    }
  }

  async function handleArchiveConversation(conversationId: string, archived: boolean): Promise<void> {
    try {
      await updateConversationApi(conversationId, { archived });
      await refreshConversations();
      if (activeConversationId === conversationId && archived && !showArchived) {
        setActiveConversationId(null);
        setMessages([]);
      }
      setNotice({ tone: "info", text: archived ? "Conversation archived." : "Conversation restored." });
    } catch (error) {
      setNotice({
        tone: "error",
        text: error instanceof Error ? error.message : "Failed to update conversation.",
      });
    }
  }

  async function handleDeleteConversation(conversationId: string): Promise<void> {
    if (loading) return;
    setNotice(null);
    try {
      await deleteConversationApi(conversationId);
      setConversations((prev) => prev.filter((item) => item.id !== conversationId));
      if (activeConversationId === conversationId) {
        setActiveConversationId(null);
        setMessages([]);
        setMessage("");
      }
      setNotice({ tone: "info", text: "Conversation deleted." });
    } catch (error) {
      setNotice({
        tone: "error",
        text: error instanceof Error ? error.message : "Failed to delete conversation.",
      });
    }
  }

  async function handleStopGeneration() {
    userStoppedRef.current = true;
    const streamId = activeStreamIdRef.current;
    if (streamId) {
      void cancelChatStreamApi(streamId).catch(() => {
        // Ignore error if stream already terminated.
      });
    }
    abortControllerRef.current?.abort();
  }

  async function handleEditAndResend(messageId: string, newContent: string) {
    if (loading || !newContent.trim()) return;
    const idx = messages.findIndex((m) => m.id === messageId);
    if (idx < 0) return;

    try {
      if (activeConversationId && !messageId.startsWith("temp-")) {
        await truncateConversationApi(activeConversationId, messageId);
      }
      setMessages(messages.slice(0, idx));
      await handleSend(newContent);
    } catch (err) {
      setNotice({
        tone: "error",
        text: err instanceof Error ? err.message : "Could not edit and resend message.",
      });
    }
  }

  async function handleRegenerate(assistantMessageId: string) {
    if (loading) return;
    const idx = messages.findIndex((m) => m.id === assistantMessageId);
    if (idx < 0) return;

    let userIdx = idx - 1;
    while (userIdx >= 0 && messages[userIdx].role !== "user") {
      userIdx -= 1;
    }
    if (userIdx < 0) return;
    const promptMsg = messages[userIdx];

    try {
      if (activeConversationId && !promptMsg.id.startsWith("temp-")) {
        await truncateConversationApi(activeConversationId, promptMsg.id);
      }
      setMessages(messages.slice(0, userIdx));
      await handleSend(promptMsg.content);
    } catch (err) {
      setNotice({
        tone: "error",
        text: err instanceof Error ? err.message : "Could not regenerate response.",
      });
    }
  }

  async function handleSaveToMemory(content: string) {
    const clean = content.trim();
    if (!clean) return;
    const firstLine = clean.split("\n")[0].replace(/^#+\s*/, "").slice(0, 72) || "Saved insight";
    try {
      await createMemoryApi({
        scope: activeProjectId ? "project" : "global",
        project_id: activeProjectId,
        title: firstLine,
        content: clean.slice(0, 4000),
        status: "candidate",
      });
      await loadWorkspaceData();
      setNotice({
        tone: "info",
        text: "Saved as candidate memory. Review & approve it under Memory to sync across AI providers.",
      });
    } catch (err) {
      setNotice({
        tone: "error",
        text: err instanceof Error ? err.message : "Could not save memory candidate.",
      });
    }
  }

  async function handleSend(overrideText?: string) {
    const trimmed = (overrideText !== undefined ? overrideText : message).trim();
    if (!trimmed || loading) return;
    if (!provider) {
      setNotice({ tone: "error", text: "No AI providers are registered." });
      return;
    }

    const tempUserId = `temp-user-${Date.now()}`;
    const tempUserMsg: ChatMessage = {
      id: tempUserId,
      role: "user",
      content: trimmed,
      created_at: new Date().toISOString(),
    };
    const tempAssistantId = `temp-assistant-${Date.now()}`;
    const tempAssistantMsg: ChatMessage = {
      id: tempAssistantId,
      role: "assistant",
      content: "",
      provider,
      model_id: modelId,
      created_at: new Date().toISOString(),
    };

    setMessages((prev) => [...prev, tempUserMsg, tempAssistantMsg]);
    if (overrideText === undefined) setMessage("");
    setNotice(null);
    setFailoverBanner(null);
    setLoading(true);

    const controller = new AbortController();
    abortControllerRef.current = controller;
    activeStreamIdRef.current = null;
    userStoppedRef.current = false;

    let streamedConvId = activeConversationId;
    let receivedStreamContent = false;
    let cancelledOnServer = false;

    try {
      await streamChatMessage(
        {
          message: trimmed,
          provider,
          model_id: provider === "auto" ? undefined : modelId || undefined,
          conversation_id: activeConversationId,
          project_id: activeProjectId,
          document_ids: attachedDocIds,
          workspace_files: attachedWorkspaceFiles,
          active_skill_ids: activeSkillIds,
        },
        (frame) => {
          if (frame.stream_id) {
            activeStreamIdRef.current = frame.stream_id;
          }
          if (frame.conversation_id) {
            streamedConvId = frame.conversation_id;
          }
          if (frame.kind === "delta" && frame.text) {
            receivedStreamContent = true;
            setMessages((prev) =>
              prev.map((m) =>
                m.id === tempAssistantId
                  ? {
                      ...m,
                      content: m.content + frame.text,
                      provider: frame.provider || m.provider,
                      model_id: frame.model_id || m.model_id,
                      routed_via: frame.routed_via ?? m.routed_via,
                    }
                  : m
              )
            );
          } else if (frame.kind === "done") {
            if (frame.routed_via) {
              setMessages((prev) =>
                prev.map((m) =>
                  m.id === tempAssistantId
                    ? { ...m, routed_via: frame.routed_via, model_id: frame.model_id || m.model_id }
                    : m
                )
              );
            }
          } else if (frame.kind === "cancelled") {
            cancelledOnServer = true;
            setMessages((prev) =>
              prev.map((m) =>
                m.id === tempAssistantId ? { ...m, stopped: true } : m
              )
            );
            setNotice({ tone: "info", text: frame.notice || "Generation stopped." });
          } else if (frame.kind === "switch" && frame.notice) {
            setFailoverBanner(frame.notice);
            if (frame.provider) setProvider(frame.provider);
            if (frame.model_id) setModelId(frame.model_id);
          } else if (frame.kind === "interrupted" && frame.notice) {
            setFailoverBanner(frame.notice);
          } else if (frame.kind === "error") {
            setNotice({ tone: "error", text: frame.detail || "Streaming error." });
          }
        },
        controller.signal
      );

      if (streamedConvId) {
        setActiveConversationId(streamedConvId);
        if (!cancelledOnServer && !userStoppedRef.current) {
          const detail = await fetchConversationDetail(streamedConvId);
          setMessages(detail.messages);
        }
      }
      await refreshConversations();
      await loadWorkspaceData();
    } catch (error) {
      const wasAborted =
        userStoppedRef.current ||
        (error instanceof DOMException && error.name === "AbortError");
      if (wasAborted) {
        if (streamedConvId) {
          setActiveConversationId(streamedConvId);
        }
        setMessages((prev) =>
          prev.map((m) => (m.id === tempAssistantId ? { ...m, stopped: true } : m))
        );
        setNotice({ tone: "info", text: "Generation stopped." });
        await refreshConversations();
      } else {
        setMessages((prev) =>
          prev.filter((m) => {
            if (m.id === tempAssistantId && !receivedStreamContent) return false;
            if (m.id === tempUserId && !receivedStreamContent) return false;
            return true;
          })
        );
        if (!receivedStreamContent && overrideText === undefined) {
          setMessage(trimmed);
        }
        setNotice({
          tone: "error",
          text: error instanceof Error ? error.message : "An unexpected error occurred.",
        });
      }
    } finally {
      activeStreamIdRef.current = null;
      abortControllerRef.current = null;
      setLoading(false);
    }
  }

  async function handleSignOut() {
    await logoutAccount();
    setUser(null);
    setConversations([]);
    setMessages([]);
    setActiveConversationId(null);
  }

  if (authChecking) {
    return (
      <div className="auth-shell">
        <div className="thinking-state">Restoring QORVEX session…</div>
      </div>
    );
  }

  if (!user) {
    return <AuthView onAuthenticated={(authedUser) => setUser(authedUser)} />;
  }

  const activeProject = projects.find((p) => p.id === activeProjectId) || null;
  const activeMemoryCount = activeProjectId
    ? memories.filter((m) => m.project_id === activeProjectId && m.status === "approved").length
    : 0;
  const activeConversation =
    conversations.find((item) => item.id === activeConversationId) || null;
  const topbarTitle =
    activeNav === "chat"
      ? activeConversation?.title || (activeProject ? `${activeProject.name} — New Chat` : "New Chat")
      : SECTION_LABELS[activeNav];
  const showWorkspaceDrawer =
    activeNav === "chat" && Boolean(activeProject?.workspace_path) && filesPanelOpen;

  return (
    <div className="studio-shell">
      <a href="#main-content" className="skip-link">
        Skip to main content
      </a>

      {mobileMenuOpen && (
        <button
          type="button"
          className="mobile-backdrop"
          aria-label="Close navigation overlay"
          onClick={() => setMobileMenuOpen(false)}
        />
      )}

      <Sidebar
        user={user}
        activeNav={activeNav}
        onSelectNav={setActiveNav}
        conversations={conversations}
        conversationsLoading={conversationsLoading}
        activeConversationId={activeConversationId}
        openingConversationId={openingConversationId}
        searchQuery={searchQuery}
        onChangeSearch={setSearchQuery}
        showArchived={showArchived}
        onToggleArchived={() => setShowArchived((prev) => !prev)}
        projects={projects}
        activeProjectId={activeProjectId}
        onChangeProject={(pid) => void handleSelectProject(pid)}
        onNewProject={() => {
          setEditingProject(null);
          setProjectModalOpen(true);
        }}
        onEditProject={(proj) => {
          setEditingProject(proj);
          setProjectModalOpen(true);
        }}
        busy={loading}
        apiStatus={apiStatus}
        mobileOpen={mobileMenuOpen}
        onCloseMobile={() => setMobileMenuOpen(false)}
        onNewConversation={handleNewConversation}
        onOpenConversation={(id) => void openConversation(id)}
        onRenameConversation={handleRenameConversation}
        onArchiveConversation={handleArchiveConversation}
        onDeleteConversation={handleDeleteConversation}
        onSignOut={() => void handleSignOut()}
      />

      <div className="main-shell">
        <header className="topbar">
          <div className="topbar-left">
            <button
              type="button"
              className="icon-button mobile-menu-btn"
              aria-label="Open navigation"
              aria-expanded={mobileMenuOpen}
              onClick={() => setMobileMenuOpen(true)}
            >
              <Menu size={17} aria-hidden="true" />
            </button>

            <div className="topbar-breadcrumb">
              <span className="topbar-section">
                {activeProject ? activeProject.name : SECTION_LABELS[activeNav]}
              </span>
              <span className="topbar-sep" aria-hidden="true">
                /
              </span>
              <h1 className="topbar-title">{topbarTitle}</h1>
            </div>
          </div>

          <div className="topbar-right">
            <span
              className={`connection-pill ${apiStatus.toLowerCase()}`}
              title={`Backend API is ${apiStatus}`}
            >
              <span className="status-dot" aria-hidden="true" />
              <span>{apiStatus === "Online" ? "Connected" : apiStatus}</span>
            </span>

            {activeNav === "chat" && activeProject?.workspace_path && (
              <button
                type="button"
                className={`icon-button ${filesPanelOpen ? "active" : ""}`}
                aria-label={filesPanelOpen ? "Hide project files" : "Show project files"}
                aria-expanded={filesPanelOpen}
                title="Project Files"
                onClick={() => setFilesPanelOpen((prev) => !prev)}
              >
                <FolderCode size={17} aria-hidden="true" />
              </button>
            )}

            <button
              type="button"
              className="icon-button inspector-toggle"
              aria-label={inspectorOpen ? "Hide inspector" : "Show inspector"}
              aria-expanded={inspectorOpen}
              title="Session Inspector"
              onClick={() => setInspectorOpen((prev) => !prev)}
            >
              {inspectorOpen ? (
                <PanelRightClose size={17} aria-hidden="true" />
              ) : (
                <PanelRightOpen size={17} aria-hidden="true" />
              )}
            </button>
          </div>
        </header>

        <div className="workspace-body">
          <main id="main-content" className="main-content">
            {activeNav !== "chat" && notice && (
              <div className="global-notice-wrap">
                <div className={`notice-banner ${notice.tone}`} role="status" aria-live="polite">
                  <span>{notice.text}</span>
                  <button
                    type="button"
                    className="notice-dismiss"
                    aria-label="Dismiss notice"
                    onClick={() => setNotice(null)}
                  >
                    <X size={14} aria-hidden="true" />
                  </button>
                </div>
              </div>
            )}

            {activeNav === "chat" && (
              <ChatWorkspace
                messages={messages}
                loading={loading}
                message={message}
                onChangeMessage={setMessage}
                onSend={(override) => void handleSend(override)}
                onStopGeneration={() => void handleStopGeneration()}
                onEditAndResend={(mid, nextText) => void handleEditAndResend(mid, nextText)}
                onRegenerate={(aid) => void handleRegenerate(aid)}
                onSaveToMemory={(content) => void handleSaveToMemory(content)}
                provider={provider}
                providers={providers}
                modelId={modelId}
                models={models}
                privacy={privacy}
                providersLoading={providersLoading}
                onSelectModel={handleSelectModel}
                onOpenSettings={handleOpenSettings}
                projects={projects}
                activeProject={activeProject}
                activeMemoryCount={activeMemoryCount}
                onSelectProject={(pid) => void handleSelectProject(pid)}
                onNewProject={() => {
                  setEditingProject(null);
                  setProjectModalOpen(true);
                }}
                onOpenFilesDrawer={() => setFilesPanelOpen(true)}
                onEditProject={() => {
                  if (activeProject) {
                    setEditingProject(activeProject);
                    setProjectModalOpen(true);
                  }
                }}
                skills={skills}
                activeSkillIds={activeSkillIds}
                onToggleSkillId={handleToggleSkillId}
                documents={documents}
                attachedDocIds={attachedDocIds}
                onToggleAttachDoc={handleToggleAttachDoc}
                attachedWorkspaceFiles={attachedWorkspaceFiles}
                onDetachWorkspaceFile={handleToggleAttachWorkspaceFile}
                onRefreshWorkspace={loadWorkspaceData}
                onNotice={setNotice}
                failoverBanner={failoverBanner}
                onDismissFailoverBanner={() => setFailoverBanner(null)}
                notice={notice}
                onDismissNotice={() => setNotice(null)}
              />
            )}

            {activeNav === "projects" && (
              <ProjectsView
                projects={projects}
                activeProjectId={activeProjectId}
                onOpenProject={handleOpenProjectWorkspace}
                onNewProject={() => {
                  setEditingProject(null);
                  setProjectModalOpen(true);
                }}
                onEditProject={(proj) => {
                  setEditingProject(proj);
                  setProjectModalOpen(true);
                }}
                onRefresh={loadWorkspaceData}
                onNotice={setNotice}
              />
            )}

            {activeNav === "knowledge" && (
              <KnowledgeView
                projects={projects}
                memories={memories}
                vaultNotes={vaultNotes}
                activeProjectId={activeProjectId}
                onNewProject={() => {
                  setEditingProject(null);
                  setProjectModalOpen(true);
                }}
                onEditProject={(proj) => {
                  setEditingProject(proj);
                  setProjectModalOpen(true);
                }}
                onSelectProject={(pid) => void handleSelectProject(pid)}
                onRefresh={loadWorkspaceData}
                onNotice={setNotice}
              />
            )}

            {activeNav === "skills" && (
              <SkillsView
                skills={skills}
                projects={projects}
                activeProjectId={activeProjectId}
                onRefresh={loadWorkspaceData}
                onNotice={setNotice}
              />
            )}

            {activeNav === "plugins" && (
              <PluginsView
                plugins={plugins}
                onRefresh={loadWorkspaceData}
                onNotice={setNotice}
              />
            )}

            {activeNav === "connectors" && (
              <ConnectorsView
                connectors={connectors}
                onRefresh={loadWorkspaceData}
                onNotice={setNotice}
              />
            )}

            {(activeNav === "settings" || activeNav === "models") && (
              <SettingsView
                user={user}
                activeTab={activeNav === "models" ? "models" : settingsTab}
                onChangeTab={(nextTab) => {
                  setSettingsTab(nextTab);
                  if (activeNav === "models" && nextTab !== "models") {
                    setActiveNav("settings");
                  } else if (activeNav === "settings" && nextTab === "models") {
                    setActiveNav("models");
                  }
                }}
                privacy={privacy}
                usage={usage}
                readiness={readiness}
                providers={providerDefs}
                models={models}
                failover={failover}
                events={failoverEvents}
                onUseModelInChat={(nextProvider, nextModelId) => {
                  handleSelectModel(nextProvider, nextModelId);
                  setActiveNav("chat");
                }}
                onRefresh={loadWorkspaceData}
                onNotice={setNotice}
              />
            )}
          </main>

          {showWorkspaceDrawer && activeProject && (
            <WorkspaceFilesPanel
              key={activeProject.id}
              project={activeProject}
              attachedFiles={attachedWorkspaceFiles}
              onToggleAttachFile={handleToggleAttachWorkspaceFile}
              onEditFolder={() => {
                setEditingProject(activeProject);
                setProjectModalOpen(true);
              }}
              onNotice={setNotice}
            />
          )}

          {inspectorOpen && (
            <InspectorPanel
              activeConversation={activeConversation}
              messageCount={messages.length}
              provider={provider}
              modelId={modelId}
              apiStatus={apiStatus}
              failover={failover}
              privacy={privacy}
            />
          )}
        </div>
      </div>

      {projectModalOpen && (
        <ProjectModal
          key={editingProject?.id || "new"}
          open={projectModalOpen}
          editingProject={editingProject}
          onClose={() => setProjectModalOpen(false)}
          onSaved={async (saved) => {
            await loadWorkspaceData();
            await handleSelectProject(saved.archived ? null : saved.id);
            setNotice({
              tone: "success",
              text: saved.archived
                ? `Archived project "${saved.name}".`
                : editingProject
                  ? `Updated project "${saved.name}".`
                  : `Created isolated project "${saved.name}".`,
            });
          }}
        />
      )}
    </div>
  );
}

export default App;
