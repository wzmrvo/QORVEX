import { useEffect, useState } from "react";
import { Menu, PanelRightClose, PanelRightOpen } from "lucide-react";
import {
  API_URL,
  deleteConversationApi,
  fetchConversationDetail,
  fetchConversations,
  fetchProviders,
  renameConversationApi,
  sendChatMessage,
} from "./api";
import { ChatWorkspace } from "./components/ChatWorkspace";
import { InspectorPanel } from "./components/InspectorPanel";
import { SecondaryViews } from "./components/SecondaryViews";
import { Sidebar } from "./components/Sidebar";
import type {
  ApiStatus,
  ChatMessage,
  Conversation,
  NavSection,
  NoticeState,
} from "./types";
import "./App.css";

const SECTION_LABELS: Record<NavSection, string> = {
  chat: "Chat",
  models: "Models",
  knowledge: "Knowledge",
  workspace: "Workspace",
};

function App() {
  const [provider, setProvider] = useState("");
  const [providers, setProviders] = useState<string[]>([]);
  const [providersLoading, setProvidersLoading] = useState(true);
  const [apiStatus, setApiStatus] = useState<ApiStatus>("Checking");

  const [activeNav, setActiveNav] = useState<NavSection>("chat");
  const [inspectorOpen, setInspectorOpen] = useState(true);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);

  const [message, setMessage] = useState("");
  const [notice, setNotice] = useState<NoticeState>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [loading, setLoading] = useState(false);

  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [activeConversationId, setActiveConversationId] = useState<string | null>(null);
  const [conversationsLoading, setConversationsLoading] = useState(true);
  const [openingConversationId, setOpeningConversationId] = useState<string | null>(null);

  async function refreshConversations(): Promise<Conversation[]> {
    setConversationsLoading(true);
    try {
      const saved = await fetchConversations();
      setConversations(saved);
      return saved;
    } catch (error) {
      setNotice({
        tone: "error",
        text:
          error instanceof Error
            ? error.message
            : "Failed to load conversations.",
      });
      return [];
    } finally {
      setConversationsLoading(false);
    }
  }

  useEffect(() => {
    async function initializeStudio() {
      try {
        const registered = await fetchProviders();
        setProviders(registered);
        setProvider((current) =>
          registered.length === 0
            ? ""
            : registered.includes(current)
              ? current
              : registered[0]
        );
        setApiStatus("Online");
      } catch {
        setApiStatus("Offline");
        setNotice({
          tone: "error",
          text: `Cannot reach QORVEX backend at ${API_URL}. Start FastAPI to continue.`,
        });
      } finally {
        setProvidersLoading(false);
      }

      const saved = await refreshConversations();
      if (saved.length > 0) {
        setOpeningConversationId(saved[0].id);
        try {
          const detail = await fetchConversationDetail(saved[0].id);
          setActiveConversationId(detail.conversation.id);
          setMessages(detail.messages);
          setActiveNav("chat");
        } catch (error) {
          setNotice({
            tone: "error",
            text:
              error instanceof Error
                ? error.message
                : "Failed to open latest conversation.",
          });
        } finally {
          setOpeningConversationId(null);
        }
      }
    }

    void initializeStudio();
  }, []);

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

  async function openConversation(conversationId: string) {
    if (loading) return;

    setOpeningConversationId(conversationId);
    setNotice(null);

    try {
      const detail = await fetchConversationDetail(conversationId);
      setActiveConversationId(detail.conversation.id);
      setMessages(detail.messages);
      setActiveNav("chat");
      setMessage("");
    } catch (error) {
      setNotice({
        tone: "error",
        text:
          error instanceof Error ? error.message : "Failed to open conversation.",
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
    setActiveNav("chat");
  }

  async function handleRenameConversation(
    conversationId: string,
    title: string
  ): Promise<boolean> {
    try {
      const updated = await renameConversationApi(conversationId, title);
      setConversations((prev) =>
        prev.map((item) => (item.id === conversationId ? updated : item))
      );
      setNotice({ tone: "success", text: "Conversation renamed." });
      return true;
    } catch (error) {
      setNotice({
        tone: "error",
        text:
          error instanceof Error
            ? error.message
            : "Failed to rename conversation.",
      });
      return false;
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
        text:
          error instanceof Error
            ? error.message
            : "Failed to delete conversation.",
      });
    }
  }

  async function handleSend() {
    const trimmed = message.trim();
    if (!trimmed || loading) return;

    if (!provider) {
      setNotice({
        tone: "error",
        text: "No registered AI providers are available yet.",
      });
      return;
    }

    const tempMessage: ChatMessage = {
      id: `temporary-${Date.now()}`,
      role: "user",
      content: trimmed,
    };

    setMessages((prev) => [...prev, tempMessage]);
    setMessage("");
    setNotice(null);
    setLoading(true);

    let conversationId = activeConversationId;

    try {
      const result = await sendChatMessage({
        message: trimmed,
        provider,
        conversation_id: conversationId,
      });

      conversationId = result.conversation_id;
      setActiveConversationId(conversationId);

      const detail = await fetchConversationDetail(conversationId);
      setMessages(detail.messages);
      await refreshConversations();
    } catch (error) {
      setNotice({
        tone: "error",
        text:
          error instanceof Error ? error.message : "An unexpected error occurred.",
      });

      if (conversationId) {
        setActiveConversationId(conversationId);
        try {
          const detail = await fetchConversationDetail(conversationId);
          setMessages(detail.messages);
        } catch {
          // Keep current view state if reload fails.
        }
        await refreshConversations();
      }
    } finally {
      setLoading(false);
    }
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
        activeNav={activeNav}
        onSelectNav={setActiveNav}
        conversations={conversations}
        conversationsLoading={conversationsLoading}
        activeConversationId={activeConversationId}
        openingConversationId={openingConversationId}
        busy={loading}
        apiStatus={apiStatus}
        mobileOpen={mobileMenuOpen}
        onCloseMobile={() => setMobileMenuOpen(false)}
        onNewConversation={handleNewConversation}
        onOpenConversation={(id) => void openConversation(id)}
        onRenameConversation={handleRenameConversation}
        onDeleteConversation={handleDeleteConversation}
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
            {activeNav === "chat" ? (
              <ChatWorkspace
                messages={messages}
                loading={loading}
                message={message}
                onChangeMessage={setMessage}
                onSend={() => void handleSend()}
                provider={provider}
                providers={providers}
                providersLoading={providersLoading}
                onChangeProvider={setProvider}
                notice={notice}
                onDismissNotice={() => setNotice(null)}
              />
            ) : (
              <SecondaryViews
                section={activeNav}
                providers={providers}
                apiStatus={apiStatus}
                conversationCount={conversations.length}
                onReturnToChat={() => setActiveNav("chat")}
              />
            )}
          </main>

          {inspectorOpen && (
            <InspectorPanel
              activeConversation={activeConversation}
              messageCount={messages.length}
              provider={provider}
              providers={providers}
              apiStatus={apiStatus}
            />
          )}
        </div>
      </div>
    </div>
  );
}

export default App;
