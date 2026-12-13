
import { useEffect, useState } from "react";
import {
  Activity, Bot, Brain, ChevronDown, ChevronRight,
  Code2, Command, Folder, GitBranch, LayoutDashboard,
  MessageSquare, Paperclip, Plus, Search, Send,
  Settings, ShieldCheck, Sparkles, Terminal, Workflow,
  Zap, Trash2
} from "lucide-react";
import "./App.css";

const API_URL = "http://127.0.0.1:8000";

const agents = [
  { name: "Planner", role: "Architecture & planning", status: "Ready", icon: Brain },
  { name: "Developer", role: "Code implementation", status: "Ready", icon: Code2 },
  { name: "Reviewer", role: "Code quality & security", status: "Offline", icon: ShieldCheck },
];

type Conversation = {
  id: string;
  title: string;
  created_at: string;
  updated_at: string;
};

type ChatMessage = {
  id: string;
  role: "user" | "assistant";
  content: string;
  provider?: string;
};

type ConversationDetail = {
  conversation: Conversation;
  messages: ChatMessage[];
};

async function fetchConversationDetail(
  conversationId: string
): Promise<ConversationDetail> {
  const response = await fetch(
    `${API_URL}/api/conversations/${conversationId}`
  );
  const data = await response.json();

  if (!response.ok) {
    throw new Error(data.detail || "Could not open conversation.");
  }

  const savedMessages: ChatMessage[] = (data.messages || []).map(
    (item: any) => ({
      id: item.id,
      role: item.role,
      content: item.content,
      provider: item.provider || undefined,
    })
  );

  return {
    conversation: data.conversation,
    messages: savedMessages,
  };
}

function App() {
  const [provider, setProvider] = useState("");
  const [providers, setProviders] = useState<string[]>([]);
  const [providersLoading, setProvidersLoading] = useState(true);
  const [apiStatus, setApiStatus] = useState("Checking");

  const [project, setProject] = useState("QORVEX Studio");
  const [message, setMessage] = useState("");
  const [notice, setNotice] = useState("");
  const [activeNav, setActiveNav] = useState("Workspace");
  const [agent, setAgent] = useState("Planner");

  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [loading, setLoading] = useState(false);

  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [activeConversationId, setActiveConversationId] = useState<string | null>(null);
  const [conversationsLoading, setConversationsLoading] = useState(true);
  const [openingConversationId, setOpeningConversationId] = useState<string | null>(null);

  const formatProvider = (name: string) =>
    name.charAt(0).toUpperCase() + name.slice(1);

  // Load registered providers.
  async function loadProviders() {
    try {
      const response = await fetch(`${API_URL}/api/providers`);

      if (!response.ok) {
        throw new Error("Could not retrieve providers.");
      }

      const data = await response.json();
      const registeredProviders: string[] = data.providers || [];

      setProviders(registeredProviders);

      if (registeredProviders.length > 0) {
        setProvider((current) =>
          registeredProviders.includes(current)
            ? current
            : registeredProviders[0]
        );
      } else {
        setProvider("");
      }

      setApiStatus("Online");
    } catch {
      setApiStatus("Offline");
      setNotice("Cannot connect to QORVEX backend. Make sure FastAPI is running.");
    } finally {
      setProvidersLoading(false);
    }
  }

  // Load saved conversations from the backend.
  async function loadConversations() {
    setConversationsLoading(true);

    try {
      const response = await fetch(`${API_URL}/api/conversations`);

      if (!response.ok) {
        throw new Error("Could not retrieve conversation history.");
      }

      const data = await response.json();
      const savedConversations: Conversation[] = data.conversations || [];

      setConversations(savedConversations);
      return savedConversations;
    } catch (error) {
      const errorMessage =
        error instanceof Error ? error.message : "Failed to load conversations.";

      setNotice(errorMessage);
      return [];
    } finally {
      setConversationsLoading(false);
    }
  }

  // Open a saved conversation and retrieve its messages.
  async function openConversation(conversationId: string) {
    if (loading) return;

    setOpeningConversationId(conversationId);
    setNotice("");

    try {
      const detail = await fetchConversationDetail(conversationId);

      setActiveConversationId(detail.conversation.id);
      setMessages(detail.messages);
      setActiveNav("AI Conversations");
      setMessage("");
    } catch (error) {
      const errorMessage =
        error instanceof Error ? error.message : "Failed to open conversation.";

      setNotice(errorMessage);
    } finally {
      setOpeningConversationId(null);
    }
  }

  // Initialize Studio and restore the latest conversation.
  useEffect(() => {
    async function initializeStudio() {
      await loadProviders();

      const savedConversations = await loadConversations();

      if (savedConversations.length > 0) {
        setOpeningConversationId(savedConversations[0].id);
        try {
          const detail = await fetchConversationDetail(savedConversations[0].id);
          setActiveConversationId(detail.conversation.id);
          setMessages(detail.messages);
          setActiveNav("AI Conversations");
          setMessage("");
        } catch (error) {
          const errorMessage =
            error instanceof Error
              ? error.message
              : "Failed to open conversation.";
          setNotice(errorMessage);
        } finally {
          setOpeningConversationId(null);
        }
      }
    }

    initializeStudio();
  }, []);

  // Start a new conversation.
  // The backend creates the record when the first message is sent.
  function handleNewConversation() {
    if (loading) return;

    setActiveConversationId(null);
    setMessages([]);
    setMessage("");
    setNotice("");
    setActiveNav("AI Conversations");
  }

  // Send a message and persist it through FastAPI.
  async function handleSend() {
    const trimmedMessage = message.trim();

    if (!trimmedMessage || loading) return;

    if (!provider) {
      setNotice("No registered AI providers are available.");
      return;
    }

    const temporaryMessage: ChatMessage = {
      id: `temporary-${Date.now()}`,
      role: "user",
      content: trimmedMessage,
    };

    setMessages((previous) => [...previous, temporaryMessage]);
    setMessage("");
    setNotice("");
    setLoading(true);

    let conversationId = activeConversationId;

    try {
      const response = await fetch(`${API_URL}/api/chat`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          message: trimmedMessage,
          provider,
          conversation_id: conversationId,
        }),
      });

      const data = await response.json();

      if (!response.ok) {
        throw new Error(data.detail || "AI request failed.");
      }

      conversationId = data.conversation_id;

      setActiveConversationId(conversationId);

      // Retrieve the actual saved messages from Supabase.
      const conversationResponse = await fetch(
        `${API_URL}/api/conversations/${conversationId}`
      );

      const conversationData = await conversationResponse.json();

      if (!conversationResponse.ok) {
        throw new Error(
          conversationData.detail || "Could not retrieve saved messages."
        );
      }

      const savedMessages: ChatMessage[] = (
        conversationData.messages || []
      ).map((item: any) => ({
        id: item.id,
        role: item.role,
        content: item.content,
        provider: item.provider || undefined,
      }));

      setMessages(savedMessages);

      // Refresh the sidebar history.
      await loadConversations();
    } catch (error) {
      const errorMessage =
        error instanceof Error ? error.message : "An unexpected error occurred.";

      setNotice(errorMessage);

      // If the backend created or updated a conversation before an error,
      // try to restore whatever was successfully saved.
      if (conversationId) {
        setActiveConversationId(conversationId);

        try {
          const savedResponse = await fetch(
            `${API_URL}/api/conversations/${conversationId}`
          );

          if (savedResponse.ok) {
            const savedData = await savedResponse.json();

            setMessages(
              (savedData.messages || []).map((item: any) => ({
                id: item.id,
                role: item.role,
                content: item.content,
                provider: item.provider || undefined,
              }))
            );
          }
        } catch {
          // Keep the existing messages if retrieval also fails.
        }

        await loadConversations();
      }
    } finally {
      setLoading(false);
    }
  }

  // Delete a saved conversation.
  async function handleDeleteConversation(conversationId: string) {
    if (loading) return;

    const confirmed = window.confirm(
      "Delete this conversation and all its messages?"
    );

    if (!confirmed) return;

    setNotice("");

    try {
      const response = await fetch(
        `${API_URL}/api/conversations/${conversationId}`,
        { method: "DELETE" }
      );

      const data = await response.json();

      if (!response.ok) {
        throw new Error(data.detail || "Could not delete conversation.");
      }

      setConversations((previous) =>
        previous.filter((item) => item.id !== conversationId)
      );

      if (activeConversationId === conversationId) {
        setActiveConversationId(null);
        setMessages([]);
        setMessage("");
      }

      setNotice("Conversation deleted successfully.");
    } catch (error) {
      const errorMessage =
        error instanceof Error ? error.message : "Failed to delete conversation.";

      setNotice(errorMessage);
    }
  }

  return (
    <div className="studio">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-icon"><Command size={21} /></div>
          <div>
            <h1>QORVEX</h1>
            <span>DEVELOPMENT STUDIO</span>
          </div>
        </div>

        <button
          className="new-project"
          onClick={() => setNotice("Project creation is planned.")}
        >
          <Plus size={17} /> New Project
        </button>

        <div className="nav-label">WORKSPACE</div>

        {[
          { name: "Workspace", icon: LayoutDashboard },
          { name: "AI Conversations", icon: MessageSquare },
          { name: "Projects", icon: Folder },
          { name: "Agents", icon: Bot },
          { name: "Knowledge", icon: Brain },
          { name: "Integrations", icon: Workflow },
        ].map((item) => (
          <button
            key={item.name}
            className={`nav-item ${activeNav === item.name ? "active" : ""}`}
            onClick={() => setActiveNav(item.name)}
          >
            <item.icon size={17} />
            {item.name}
          </button>
        ))}

        {/* Persistent conversation history */}
        <div className="conversation-history">
          <div className="conversation-history-heading">
            <span className="nav-label">RECENT CONVERSATIONS</span>
            <span className="conversation-count">{conversations.length}</span>
          </div>

          {conversationsLoading ? (
            <div className="conversation-empty">Loading history...</div>
          ) : conversations.length === 0 ? (
            <div className="conversation-empty">
              No saved conversations yet.
            </div>
          ) : (
            conversations.map((item) => (
              <div
                key={item.id}
                className={`conversation-item ${
                  activeConversationId === item.id ? "active" : ""
                }`}
              >
                <button
                  className="conversation-open"
                  onClick={() => openConversation(item.id)}
                  disabled={loading || openingConversationId !== null}
                  title={item.title}
                >
                  <MessageSquare size={14} />
                  <span>
                    {openingConversationId === item.id
                      ? "Opening..."
                      : item.title}
                  </span>
                </button>

                <button
                  className="conversation-delete"
                  title="Delete conversation"
                  aria-label={`Delete ${item.title}`}
                  onClick={() => handleDeleteConversation(item.id)}
                  disabled={loading}
                >
                  <Trash2 size={13} />
                </button>
              </div>
            ))
          )}
        </div>

        <div className="nav-label project-label">YOUR PROJECTS</div>

        <button
          className="project-link"
          onClick={() => setProject("QORVEX Studio")}
        >
          <span className="project-dot green" />
          QORVEX Studio
        </button>

        <button
          className="project-link"
          onClick={() => setProject("DocuSecure")}
        >
          <span className="project-dot purple" />
          DocuSecure
        </button>

        <button
          className="project-link"
          onClick={() => setProject("Qorvex Platform")}
        >
          <span className="project-dot blue" />
          Qorvex Platform
        </button>

        <div className="sidebar-bottom">
          <div className="connection">
            <span className="online-dot" />
            Local environment
            <span className="connection-status">{apiStatus}</span>
          </div>

          <button
            className="nav-item"
            onClick={() => setActiveNav("Settings")}
          >
            <Settings size={17} /> Settings
          </button>

          <div className="user-profile">
            <div className="avatar">D</div>
            <div>
              <strong>Workspace Owner</strong>
              <span>Personal workspace</span>
            </div>
          </div>
        </div>
      </aside>

      <main className="main">
        <header className="topbar">
          <div className="breadcrumb">
            <span>Workspace</span>
            <ChevronRight size={14} />
            <strong>{activeNav}</strong>
          </div>

          <div className="top-actions">
            <div className="environment">
              <span
                className={`online-dot ${
                  apiStatus !== "Online" ? "offline-dot" : ""
                }`}
              />
              {apiStatus === "Online" ? "Connected" : apiStatus}
            </div>

            <button
              className="icon-button"
              title="Search"
              onClick={() => setNotice("Search is planned.")}
            >
              <Search size={18} />
            </button>

            <button
              className="icon-button"
              title="Settings"
              onClick={() => setActiveNav("Settings")}
            >
              <Settings size={18} />
            </button>
          </div>
        </header>

        <div className="content">
          <section className="welcome">
            <div className="eyebrow">
              <Sparkles size={14} /> YOUR AI DEVELOPMENT ENVIRONMENT
            </div>
            <h2>Build something <span>extraordinary.</span></h2>
            <p>
              Coordinate AI agents, develop projects, and manage your entire
              workflow in one workspace.
            </p>
          </section>

          <section className="overview-grid">
            <div className="overview-card">
              <div className="card-icon purple-icon"><Folder size={19} /></div>
              <div>
                <span>Active Project</span>
                <strong>{project}</strong>
              </div>
              <ChevronDown size={16} className="muted-icon" />
            </div>

            <div className="overview-card">
              <div className="card-icon green-icon"><Bot size={19} /></div>
              <div>
                <span>AI Providers</span>
                <strong>{providers.length} Registered</strong>
              </div>
              <span className="status-pill">{apiStatus}</span>
            </div>

            <div className="overview-card">
              <div className="card-icon blue-icon"><Activity size={19} /></div>
              <div>
                <span>Execution</span>
                <strong>Local Runtime</strong>
              </div>
              <span className="status-pill">Ready</span>
            </div>
          </section>

          <section className="workspace-grid">
            <div className="chat-panel panel">
              <div className="panel-header">
                <div>
                  <div className="panel-title">
                    <MessageSquare size={17} /> AI Workspace
                  </div>
                  <span className="panel-subtitle">
                    {activeConversationId
                      ? "Continuing a saved conversation"
                      : "Start a new development conversation"}
                  </span>
                </div>

                <button
                  className="icon-button"
                  title="New conversation"
                  onClick={handleNewConversation}
                  disabled={loading}
                >
                  <Plus size={18} />
                </button>
              </div>

              <div className="chat-body">
                {messages.length === 0 && (
                  <>
                    <div className="assistant-welcome">
                      <div className="assistant-symbol">
                        <Sparkles size={23} />
                      </div>
                      <h3>What are we building today?</h3>
                      <p>
                        Describe a task, explore an idea, or ask an AI agent
                        to help with your project.
                      </p>
                    </div>

                    <div className="suggestions">
                      {[
                        "Plan a new software project",
                        "Analyze my project architecture",
                        "Help me debug an issue",
                        "Review my code for security",
                      ].map((suggestion) => (
                        <button
                          key={suggestion}
                          onClick={() => setMessage(suggestion)}
                        >
                          <span>{suggestion}</span>
                          <ChevronRight size={15} />
                        </button>
                      ))}
                    </div>
                  </>
                )}

                {messages.map((item) => (
                  <div
                    key={item.id}
                    className={`message-row ${item.role}`}
                  >
                    <div className="message-avatar">
                      {item.role === "assistant"
                        ? <Sparkles size={16} />
                        : "D"}
                    </div>

                    <div className="message-content">
                      <div className="message-meta">
                        <strong>
                          {item.role === "user"
                            ? "You"
                            : formatProvider(item.provider || provider)}
                        </strong>
                        {item.role === "assistant" && (
                          <span>AI Provider</span>
                        )}
                      </div>
                      <div className="message-text">{item.content}</div>
                    </div>
                  </div>
                ))}

                {loading && (
                  <div className="message-row assistant">
                    <div className="message-avatar">
                      <Sparkles size={16} />
                    </div>
                    <div className="message-content">
                      <div className="message-meta">
                        <strong>{formatProvider(provider)}</strong>
                      </div>
                      <div className="loading-indicator">Thinking...</div>
                    </div>
                  </div>
                )}

                {notice && <div className="notice">{notice}</div>}
              </div>

              <div className="composer">
                <textarea
                  placeholder="Describe what you want to build..."
                  value={message}
                  disabled={loading}
                  onChange={(e) => setMessage(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" && !e.shiftKey) {
                      e.preventDefault();
                      handleSend();
                    }
                  }}
                />

                <div className="composer-footer">
                  <div className="composer-tools">
                    <button
                      title="Attach file"
                      onClick={() =>
                        setNotice(
                          "File attachments are planned for a later checkpoint."
                        )
                      }
                    >
                      <Paperclip size={17} />
                    </button>

                    <div className="provider-select">
                      <Zap size={14} />
                      <select
                        value={provider}
                        disabled={
                          loading ||
                          providersLoading ||
                          providers.length === 0
                        }
                        onChange={(e) => setProvider(e.target.value)}
                      >
                        {providersLoading && (
                          <option>Loading providers...</option>
                        )}
                        {!providersLoading && providers.length === 0 && (
                          <option value="">No providers available</option>
                        )}
                        {providers.map((item) => (
                          <option key={item} value={item}>
                            {formatProvider(item)}
                          </option>
                        ))}
                      </select>
                      <ChevronDown size={13} />
                    </div>
                  </div>

                  <button
                    className="send-button"
                    onClick={handleSend}
                    disabled={!message.trim() || loading || !provider}
                  >
                    <Send size={16} />
                    {loading ? "Sending..." : "Send"}
                  </button>
                </div>
              </div>
            </div>

            <div className="right-column">
              <div className="panel agents-panel">
                <div className="panel-header">
                  <div>
                    <div className="panel-title">
                      <Bot size={17} /> AI Agents
                    </div>
                    <span className="panel-subtitle">
                      Specialized AI roles
                    </span>
                  </div>
                  <button
                    className="text-button"
                    onClick={() => setActiveNav("Agents")}
                  >
                    View all
                  </button>
                </div>

                <div className="agent-list">
                  {agents.map((item) => (
                    <button
                      className={`agent-item ${
                        agent === item.name ? "selected" : ""
                      }`}
                      key={item.name}
                      onClick={() => setAgent(item.name)}
                    >
                      <div className="agent-icon">
                        <item.icon size={17} />
                      </div>
                      <div className="agent-info">
                        <strong>{item.name}</strong>
                        <span>{item.role}</span>
                      </div>
                      <span
                        className={`agent-status ${
                          item.status === "Ready" ? "ready" : ""
                        }`}
                      >
                        {item.status}
                      </span>
                    </button>
                  ))}
                </div>

                <div className="selected-agent">
                  Selected agent: <strong>{agent}</strong>
                </div>
              </div>

              <div className="panel activity-panel">
                <div className="panel-header">
                  <div>
                    <div className="panel-title">
                      <Activity size={17} /> Environment
                    </div>
                    <span className="panel-subtitle">
                      Runtime information
                    </span>
                  </div>
                </div>

                <div className="runtime-row">
                  <Terminal size={16} />
                  <span>Local terminal</span>
                  <span className="runtime-value">Available</span>
                </div>
                <div className="runtime-row">
                  <GitBranch size={16} />
                  <span>Git integration</span>
                  <span className="runtime-value">Planned</span>
                </div>
                <div className="runtime-row">
                  <Brain size={16} />
                  <span>Shared memory</span>
                  <span className="runtime-value">Planned</span>
                </div>
                <div className="runtime-row">
                  <Workflow size={16} />
                  <span>Cloud execution</span>
                  <span className="runtime-value">Planned</span>
                </div>
              </div>
            </div>
          </section>

          <footer className="footer">
            <span>
              QORVEX Studio
              <span className="footer-separator">/</span>
              Development Preview
            </span>
            <span>
              <span
                className={`online-dot ${
                  apiStatus !== "Online" ? "offline-dot" : ""
                }`}
              />
              {apiStatus === "Online"
                ? "Backend connected"
                : "Backend unavailable"}
            </span>
          </footer>
        </div>
      </main>
    </div>
  );
}

export default App;
