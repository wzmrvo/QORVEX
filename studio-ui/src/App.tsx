import { useCallback, useEffect, useState } from "react";
import { Menu, PanelRightClose, PanelRightOpen, X } from "lucide-react";
import {
  API_URL,
  deleteConversationApi,
  fetchCatalog,
  fetchConversationDetail,
  fetchConversations,
  fetchDocuments,
  fetchFailoverEvents,
  fetchFailoverSettings,
  fetchGeneratedFiles,
  fetchMe,
  fetchMemories,
  fetchPrivacySettings,
  fetchProjects,
  fetchProviders,
  fetchReadiness,
  fetchUsage,
  fetchVaultNotes,
  getStoredToken,
  logoutAccount,
  setStoredToken,
  streamChatMessage,
  updateConversationApi,
} from "./api";
import { AuthView } from "./components/AuthView";
import { ChatWorkspace } from "./components/ChatWorkspace";
import { DocumentsView } from "./components/DocumentsView";
import { InspectorPanel } from "./components/InspectorPanel";
import { KnowledgeView } from "./components/KnowledgeView";
import { ModelsView } from "./components/ModelsView";
import { SettingsView } from "./components/SettingsView";
import { Sidebar } from "./components/Sidebar";
import type {
  ApiStatus,
  AuthUser,
  ChatMessage,
  Conversation,
  DocumentRecord,
  FailoverEvent,
  FailoverSettings,
  GeneratedFileRecord,
  MemoryItem,
  ModelEntry,
  NavSection,
  NoticeState,
  PrivacySettings,
  ProjectItem,
  ProviderDef,
  ReadinessInfo,
  UsageSummary,
  VaultNoteSummary,
} from "./types";
import "./App.css";

const SECTION_LABELS: Record<NavSection, string> = {
  chat: "Chat",
  documents: "Documents",
  knowledge: "Knowledge",
  models: "Models",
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
  const [inspectorOpen, setInspectorOpen] = useState(true);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);

  const [message, setMessage] = useState("");
  const [notice, setNotice] = useState<NoticeState>(null);
  const [failoverBanner, setFailoverBanner] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [loading, setLoading] = useState(false);

  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [activeConversationId, setActiveConversationId] = useState<string | null>(null);
  const [conversationsLoading, setConversationsLoading] = useState(false);
  const [openingConversationId, setOpeningConversationId] = useState<string | null>(null);
  const [searchQuery, setSearchQuery] = useState("");
  const [showArchived, setShowArchived] = useState(false);

  const [projects, setProjects] = useState<ProjectItem[]>([]);
  const [activeProjectId, setActiveProjectId] = useState<string | null>(null);
  const [memories, setMemories] = useState<MemoryItem[]>([]);
  const [vaultNotes, setVaultNotes] = useState<VaultNoteSummary[]>([]);
  const [documents, setDocuments] = useState<DocumentRecord[]>([]);
  const [generatedFiles, setGeneratedFiles] = useState<GeneratedFileRecord[]>([]);
  const [failover, setFailover] = useState<FailoverSettings>(DEFAULT_FAILOVER);
  const [privacy, setPrivacy] = useState<PrivacySettings>(DEFAULT_PRIVACY);
  const [failoverEvents, setFailoverEvents] = useState<FailoverEvent[]>([]);
  const [usage, setUsage] = useState<UsageSummary>(EMPTY_USAGE);

  const refreshConversations = useCallback(
    async (queryText = searchQuery, archived = showArchived): Promise<Conversation[]> => {
      setConversationsLoading(true);
      try {
        const saved = await fetchConversations(queryText, archived);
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
    [searchQuery, showArchived]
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
        genList,
        foSettings,
        privSettings,
        foEvents,
        usageInfo,
      ] = await Promise.all([
        fetchProviders(),
        fetchCatalog(),
        fetchReadiness(),
        fetchProjects(),
        fetchMemories(),
        fetchVaultNotes(),
        fetchDocuments(),
        fetchGeneratedFiles(),
        fetchFailoverSettings(),
        fetchPrivacySettings(),
        fetchFailoverEvents(),
        fetchUsage(),
      ]);

      setProviders(regProviders);
      setProviderDefs(catalogData.providers);
      setModels(catalogData.models);
      setReadiness(readyInfo);
      setProjects(projList);
      setMemories(memList);
      setVaultNotes(notesList);
      setDocuments(docList);
      setGeneratedFiles(genList);
      setFailover(foSettings);
      setPrivacy(privSettings);
      setFailoverEvents(foEvents);
      setUsage(usageInfo);
      setApiStatus("Online");

      if (regProviders.length > 0) {
        const defaultProv = regProviders.includes("gemini") ? "gemini" : regProviders[0];
        setProvider((curr) => (regProviders.includes(curr) ? curr : defaultProv));
        const matchingModel = catalogData.models.find((m) => m.provider === defaultProv);
        if (matchingModel) {
          setModelId((curr) =>
            catalogData.models.some((m) => m.model_id === curr) ? curr : matchingModel.model_id
          );
        }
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
      const saved = await refreshConversations("", false);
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
  }, [user, loadWorkspaceData, refreshConversations]);

  useEffect(() => {
    if (!user) return;
    const handle = window.setTimeout(() => {
      void refreshConversations(searchQuery, showArchived);
    }, 150);
    return () => window.clearTimeout(handle);
  }, [user, searchQuery, showArchived, refreshConversations]);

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

  function handleProviderChange(nextProvider: string) {
    setProvider(nextProvider);
    const firstModel = models.find((m) => m.provider === nextProvider);
    if (firstModel) {
      setModelId(firstModel.model_id);
    }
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

  async function handleSend(overrideText?: string) {
    const trimmed = (overrideText !== undefined ? overrideText : message).trim();
    if (!trimmed || loading) return;
    if (!provider) {
      setNotice({ tone: "error", text: "No AI providers are registered." });
      return;
    }

    const tempUserMsg: ChatMessage = {
      id: `temp-user-${Date.now()}`,
      role: "user",
      content: trimmed,
    };
    const tempAssistantId = `temp-assistant-${Date.now()}`;
    const tempAssistantMsg: ChatMessage = {
      id: tempAssistantId,
      role: "assistant",
      content: "",
      provider,
      model_id: modelId,
    };

    setMessages((prev) => [...prev, tempUserMsg, tempAssistantMsg]);
    if (overrideText === undefined) setMessage("");
    setNotice(null);
    setFailoverBanner(null);
    setLoading(true);

    let streamedConvId = activeConversationId;

    try {
      await streamChatMessage(
        {
          message: trimmed,
          provider,
          model_id: modelId || undefined,
          conversation_id: activeConversationId,
          project_id: activeProjectId,
        },
        (frame) => {
          if (frame.conversation_id) {
            streamedConvId = frame.conversation_id;
          }
          if (frame.kind === "delta" && frame.text) {
            setMessages((prev) =>
              prev.map((m) =>
                m.id === tempAssistantId
                  ? {
                      ...m,
                      content: m.content + frame.text,
                      provider: frame.provider || m.provider,
                      model_id: frame.model_id || m.model_id,
                    }
                  : m
              )
            );
          } else if (frame.kind === "switch" && frame.notice) {
            setFailoverBanner(frame.notice);
            if (frame.provider) setProvider(frame.provider);
            if (frame.model_id) setModelId(frame.model_id);
          } else if (frame.kind === "interrupted" && frame.notice) {
            setFailoverBanner(frame.notice);
          } else if (frame.kind === "error") {
            setNotice({ tone: "error", text: frame.detail || "Streaming error." });
          }
        }
      );

      if (streamedConvId) {
        setActiveConversationId(streamedConvId);
        const detail = await fetchConversationDetail(streamedConvId);
        setMessages(detail.messages);
      }
      await refreshConversations();
      await loadWorkspaceData();
    } catch (error) {
      setMessages((prev) => prev.filter((m) => m.id !== tempAssistantId || m.content.length > 0));
      setNotice({
        tone: "error",
        text: error instanceof Error ? error.message : "An unexpected error occurred.",
      });
    } finally {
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

  const activeConversation =
    conversations.find((item) => item.id === activeConversationId) || null;
  const topbarTitle =
    activeNav === "chat"
      ? activeConversation?.title || "New Conversation"
      : SECTION_LABELS[activeNav];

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
        onChangeProject={setActiveProjectId}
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
              <span className="topbar-section">{SECTION_LABELS[activeNav]}</span>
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

            <button
              type="button"
              className="icon-button inspector-toggle"
              aria-label={inspectorOpen ? "Hide inspector" : "Show inspector"}
              aria-expanded={inspectorOpen}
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
                provider={provider}
                providers={providers}
                modelId={modelId}
                models={models}
                providersLoading={providersLoading}
                onChangeProvider={handleProviderChange}
                onChangeModel={setModelId}
                failoverBanner={failoverBanner}
                onDismissFailoverBanner={() => setFailoverBanner(null)}
                notice={notice}
                onDismissNotice={() => setNotice(null)}
              />
            )}

            {activeNav === "documents" && (
              <DocumentsView
                documents={documents}
                generatedFiles={generatedFiles}
                activeProjectId={activeProjectId}
                models={models}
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
                onRefresh={loadWorkspaceData}
                onNotice={setNotice}
              />
            )}

            {activeNav === "models" && (
              <ModelsView
                providers={providerDefs}
                models={models}
                failover={failover}
                events={failoverEvents}
                onRefresh={loadWorkspaceData}
                onNotice={setNotice}
              />
            )}

            {activeNav === "settings" && (
              <SettingsView
                user={user}
                privacy={privacy}
                usage={usage}
                readiness={readiness}
                onRefresh={loadWorkspaceData}
                onNotice={setNotice}
              />
            )}
          </main>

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
    </div>
  );
}

export default App;
