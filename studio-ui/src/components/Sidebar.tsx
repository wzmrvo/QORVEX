import { useEffect, useRef, useState } from "react";
import {
  BookOpen,
  Check,
  Command,
  Cpu,
  FolderGit2,
  MessageSquare,
  Pencil,
  Plus,
  Trash2,
  X,
} from "lucide-react";
import type { ApiStatus, Conversation, NavSection } from "../types";

type SidebarProps = {
  activeNav: NavSection;
  onSelectNav: (nav: NavSection) => void;
  conversations: Conversation[];
  conversationsLoading: boolean;
  activeConversationId: string | null;
  openingConversationId: string | null;
  busy: boolean;
  apiStatus: ApiStatus;
  mobileOpen: boolean;
  onCloseMobile: () => void;
  onNewConversation: () => void;
  onOpenConversation: (conversationId: string) => void;
  onRenameConversation: (conversationId: string, title: string) => Promise<boolean>;
  onDeleteConversation: (conversationId: string) => Promise<void>;
};

const NAV_ITEMS: Array<{ id: NavSection; label: string; icon: typeof MessageSquare }> = [
  { id: "chat", label: "Chat", icon: MessageSquare },
  { id: "models", label: "Models", icon: Cpu },
  { id: "knowledge", label: "Knowledge", icon: BookOpen },
  { id: "workspace", label: "Workspace", icon: FolderGit2 },
];

export function Sidebar({
  activeNav,
  onSelectNav,
  conversations,
  conversationsLoading,
  activeConversationId,
  openingConversationId,
  busy,
  apiStatus,
  mobileOpen,
  onCloseMobile,
  onNewConversation,
  onOpenConversation,
  onRenameConversation,
  onDeleteConversation,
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

  const statusTone =
    apiStatus === "Online" ? "online" : apiStatus === "Offline" ? "offline" : "checking";

  return (
    <aside
      className={`sidebar ${mobileOpen ? "open" : ""}`}
      aria-label="Primary navigation"
    >
      <div className="sidebar-header">
        <div className="brand">
          <div className="brand-mark" aria-hidden="true">
            <Command size={16} />
          </div>
          <div className="brand-copy">
            <span className="brand-name" translate="no">
              QORVEX
            </span>
            <span className="brand-sub">Studio</span>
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
          <span className="section-heading">Conversations</span>
          <span className="count-badge">{conversations.length}</span>
        </div>

        <div className="history-list">
          {conversationsLoading ? (
            <div className="history-empty">Loading conversations…</div>
          ) : conversations.length === 0 ? (
            <div className="history-empty">No saved conversations yet.</div>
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
                <div
                  key={item.id}
                  className={`history-row ${isActive ? "active" : ""}`}
                >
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
          <span className="runtime-label">FastAPI Runtime</span>
          <span className={`runtime-badge ${statusTone}`}>{apiStatus}</span>
        </div>
      </div>
    </aside>
  );
}
