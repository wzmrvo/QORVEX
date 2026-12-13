import { useEffect, useRef, useState } from "react";
import {
  Archive,
  ArchiveRestore,
  BookOpen,
  Boxes,
  Check,
  Command,
  Cpu,
  FolderCog,
  FolderKanban,
  FolderPlus,
  LogOut,
  MessageSquare,
  Pencil,
  Plug,
  Plus,
  Search,
  Settings,
  Trash2,
  Wand2,
  X,
} from "lucide-react";
import type { ApiStatus, AuthUser, Conversation, NavSection, ProjectItem } from "../types";

type SidebarProps = {
  user: AuthUser;
  activeNav: NavSection;
  onSelectNav: (nav: NavSection) => void;
  conversations: Conversation[];
  conversationsLoading: boolean;
  activeConversationId: string | null;
  openingConversationId: string | null;
  searchQuery: string;
  onChangeSearch: (q: string) => void;
  showArchived: boolean;
  onToggleArchived: () => void;
  projects: ProjectItem[];
  activeProjectId: string | null;
  onChangeProject: (projectId: string | null) => void;
  onNewProject: () => void;
  onEditProject: (project: ProjectItem) => void;
  busy: boolean;
  apiStatus: ApiStatus;
  mobileOpen: boolean;
  onCloseMobile: () => void;
  onNewConversation: () => void;
  onOpenConversation: (conversationId: string) => void;
  onRenameConversation: (conversationId: string, title: string) => Promise<boolean>;
  onArchiveConversation: (conversationId: string, archived: boolean) => Promise<void>;
  onDeleteConversation: (conversationId: string) => Promise<void>;
  onSignOut: () => void;
};

const NAV_ITEMS: Array<{ id: NavSection; label: string; icon: typeof MessageSquare }> = [
  { id: "chat", label: "Chat", icon: MessageSquare },
  { id: "projects", label: "Projects", icon: FolderKanban },
  { id: "knowledge", label: "Memory", icon: BookOpen },
  { id: "skills", label: "Skills", icon: Wand2 },
  { id: "plugins", label: "Plugins", icon: Boxes },
  { id: "connectors", label: "Connectors", icon: Plug },
  { id: "models", label: "Models & Providers", icon: Cpu },
  { id: "settings", label: "Settings", icon: Settings },
];

export function Sidebar({
  user,
  activeNav,
  onSelectNav,
  conversations,
  conversationsLoading,
  activeConversationId,
  openingConversationId,
  searchQuery,
  onChangeSearch,
  showArchived,
  onToggleArchived,
  projects,
  activeProjectId,
  onChangeProject,
  onNewProject,
  onEditProject,
  busy,
  apiStatus,
  mobileOpen,
  onCloseMobile,
  onNewConversation,
  onOpenConversation,
  onRenameConversation,
  onArchiveConversation,
  onDeleteConversation,
  onSignOut,
}: SidebarProps) {
  const [editingId, setEditingId] = useState<string | null>(null);
  const [draftTitle, setDraftTitle] = useState("");
  const [savingRename, setSavingRename] = useState(false);
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const renameInputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (editingId && renameInputRef.current) {
      renameInputRef.current.focus();
      renameInputRef.current.select();
    }
  }, [editingId]);

  function startRename(item: Conversation) {
    setConfirmDeleteId(null);
    setEditingId(item.id);
    setDraftTitle(item.title);
  }

  function cancelRename() {
    setEditingId(null);
    setDraftTitle("");
  }

  async function commitRename(conversationId: string) {
    const trimmed = draftTitle.trim();
    if (!trimmed || savingRename) {
      cancelRename();
      return;
    }
    setSavingRename(true);
    const saved = await onRenameConversation(conversationId, trimmed);
    setSavingRename(false);
    if (saved) {
      setEditingId(null);
      setDraftTitle("");
    }
  }

  async function confirmDelete(conversationId: string) {
    if (deletingId) return;
    setDeletingId(conversationId);
    await onDeleteConversation(conversationId);
    setDeletingId(null);
    setConfirmDeleteId(null);
  }

  const activeProject = projects.find((p) => p.id === activeProjectId) || null;
  const statusTone =
    apiStatus === "Online" ? "online" : apiStatus === "Offline" ? "offline" : "checking";

  return (
    <aside className={`sidebar ${mobileOpen ? "open" : ""}`} aria-label="Primary navigation">
      <div className="sidebar-header">
        <div className="brand">
          <div className="brand-mark" aria-hidden="true">
            <Command size={16} />
          </div>
          <div className="brand-copy">
            <span className="brand-name" translate="no">
              QORVEX
            </span>
            <span className="brand-sub">AI Dev Workspace</span>
          </div>
        </div>

        <button
          type="button"
          className="icon-button mobile-close"
          onClick={onCloseMobile}
          aria-label="Close navigation"
        >
          <X size={16} aria-hidden="true" />
        </button>
      </div>

      <div className="sidebar-project">
        <div className="project-header-row">
          <label htmlFor="sidebar-project-select" className="section-heading">
            Project
          </label>
          <div className="project-header-actions">
            {activeProject && (
              <button
                type="button"
                className="row-action-btn"
                aria-label={`Configure ${activeProject.name}`}
                title="Edit project & folder"
                onClick={() => onEditProject(activeProject)}
              >
                <FolderCog size={13} aria-hidden="true" />
              </button>
            )}
            <button
              type="button"
              className="row-action-btn"
              aria-label="Create new project"
              title="Create new project"
              onClick={onNewProject}
            >
              <FolderPlus size={13} aria-hidden="true" />
            </button>
          </div>
        </div>

        <select
          id="sidebar-project-select"
          className="sidebar-select"
          value={activeProjectId || ""}
          onChange={(e) => onChangeProject(e.target.value || null)}
        >
          <option value="">Personal Workspace</option>
          {projects.map((p) => (
            <option key={p.id} value={p.id}>
              {p.name}
            </option>
          ))}
        </select>

        {activeProject?.workspace_path && (
          <div className="project-path-caption mono truncate-text" title={activeProject.workspace_path}>
            {activeProject.workspace_path}
          </div>
        )}
      </div>

      <button
        type="button"
        className="new-chat-button"
        onClick={() => {
          onNewConversation();
          onCloseMobile();
        }}
        disabled={busy}
      >
        <Plus size={15} aria-hidden="true" />
        <span>New Chat</span>
      </button>

      <nav className="sidebar-nav" aria-label="Workspace sections">
        {NAV_ITEMS.map((item) => {
          const Icon = item.icon;
          const isActive = activeNav === item.id;
          return (
            <button
              key={item.id}
              type="button"
              className={`nav-button ${isActive ? "active" : ""}`}
              aria-current={isActive ? "page" : undefined}
              onClick={() => {
                onSelectNav(item.id);
                onCloseMobile();
              }}
            >
              <Icon size={16} aria-hidden="true" />
              <span>{item.label}</span>
            </button>
          );
        })}
      </nav>

      <div className="history-section">
        <div className="history-header">
          <span className="section-heading">
            {showArchived
              ? "Archived"
              : activeProject
                ? "Project Chats"
                : "Personal Chats"}
          </span>
          <div className="history-header-actions">
            <button
              type="button"
              className={`row-action-btn ${showArchived ? "confirm" : ""}`}
              aria-label={showArchived ? "Show active chats" : "Show archived chats"}
              title={showArchived ? "Show active chats" : "Show archived chats"}
              onClick={onToggleArchived}
            >
              <Archive size={13} aria-hidden="true" />
            </button>
            <span className="count-badge">{conversations.length}</span>
          </div>
        </div>

        <div className="history-search-wrap">
          <Search size={13} className="history-search-icon" aria-hidden="true" />
          <label htmlFor="conversation-search" className="sr-only">
            Search conversations
          </label>
          <input
            id="conversation-search"
            type="search"
            className="history-search-input"
            placeholder="Search chats…"
            value={searchQuery}
            onChange={(e) => onChangeSearch(e.target.value)}
          />
        </div>

        <div className="history-list">
          {conversationsLoading ? (
            <div className="history-empty">Loading chats…</div>
          ) : conversations.length === 0 ? (
            <div className="history-empty">
              {showArchived
                ? "No archived chats."
                : activeProject
                  ? `No chats in ${activeProject.name} yet.`
                  : "No personal chats yet."}
            </div>
          ) : (
            conversations.map((item) => {
              const isActive = activeConversationId === item.id;
              const isEditing = editingId === item.id;
              const isConfirmingDelete = confirmDeleteId === item.id;
              const isOpening = openingConversationId === item.id;

              if (isEditing) {
                return (
                  <div key={item.id} className="history-row editing">
                    <label htmlFor={`rename-${item.id}`} className="sr-only">
                      Rename conversation
                    </label>
                    <input
                      ref={renameInputRef}
                      id={`rename-${item.id}`}
                      type="text"
                      className="history-rename-input"
                      value={draftTitle}
                      disabled={savingRename}
                      onChange={(e) => setDraftTitle(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter") {
                          e.preventDefault();
                          void commitRename(item.id);
                        } else if (e.key === "Escape") {
                          e.preventDefault();
                          cancelRename();
                        }
                      }}
                    />
                    <button
                      type="button"
                      className="row-action-btn confirm"
                      aria-label="Save title"
                      disabled={savingRename}
                      onClick={() => void commitRename(item.id)}
                    >
                      <Check size={14} aria-hidden="true" />
                    </button>
                    <button
                      type="button"
                      className="row-action-btn"
                      aria-label="Cancel rename"
                      disabled={savingRename}
                      onClick={cancelRename}
                    >
                      <X size={14} aria-hidden="true" />
                    </button>
                  </div>
                );
              }

              if (isConfirmingDelete) {
                return (
                  <div key={item.id} className="history-row confirming-delete">
                    <span className="delete-prompt">Delete chat?</span>
                    <div className="delete-confirm-actions">
                      <button
                        type="button"
                        className="inline-confirm-btn danger"
                        disabled={deletingId === item.id}
                        onClick={() => void confirmDelete(item.id)}
                      >
                        {deletingId === item.id ? "Deleting…" : "Delete"}
                      </button>
                      <button
                        type="button"
                        className="inline-confirm-btn"
                        disabled={deletingId === item.id}
                        onClick={() => setConfirmDeleteId(null)}
                      >
                        Cancel
                      </button>
                    </div>
                  </div>
                );
              }

              return (
                <div key={item.id} className={`history-row ${isActive ? "active" : ""}`}>
                  <button
                    type="button"
                    className="history-open-btn"
                    title={item.title}
                    disabled={busy || openingConversationId !== null}
                    onClick={() => {
                      onOpenConversation(item.id);
                      onCloseMobile();
                    }}
                  >
                    <span className="history-title">
                      {isOpening ? "Opening…" : item.title}
                    </span>
                  </button>

                  <div className="row-actions">
                    <button
                      type="button"
                      className="row-action-btn"
                      aria-label={`Rename ${item.title}`}
                      disabled={busy}
                      onClick={() => startRename(item)}
                    >
                      <Pencil size={13} aria-hidden="true" />
                    </button>
                    <button
                      type="button"
                      className="row-action-btn"
                      aria-label={
                        item.archived ? `Unarchive ${item.title}` : `Archive ${item.title}`
                      }
                      disabled={busy}
                      onClick={() => void onArchiveConversation(item.id, !item.archived)}
                    >
                      {item.archived ? (
                        <ArchiveRestore size={13} aria-hidden="true" />
                      ) : (
                        <Archive size={13} aria-hidden="true" />
                      )}
                    </button>
                    <button
                      type="button"
                      className="row-action-btn danger"
                      aria-label={`Delete ${item.title}`}
                      disabled={busy}
                      onClick={() => {
                        setEditingId(null);
                        setConfirmDeleteId(item.id);
                      }}
                    >
                      <Trash2 size={13} aria-hidden="true" />
                    </button>
                  </div>
                </div>
              );
            })
          )}
        </div>
      </div>

      <div className="sidebar-footer">
        <div className="runtime-status">
          <span className={`status-dot ${statusTone}`} aria-hidden="true" />
          <span className="runtime-label" title={user.email}>
            {user.email}
          </span>
          <button
            type="button"
            className="row-action-btn"
            aria-label="Sign out"
            title="Sign out"
            onClick={onSignOut}
          >
            <LogOut size={14} aria-hidden="true" />
          </button>
        </div>
      </div>
    </aside>
  );
}
