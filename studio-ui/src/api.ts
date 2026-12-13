import type {
  AuthUser,
  ChatMessage,
  Conversation,
  ConversationDetail,
  DocumentRecord,
  FailoverEvent,
  FailoverSettings,
  GeneratedFileRecord,
  MemoryItem,
  ModelEntry,
  PrivacySettings,
  ProjectItem,
  ProviderDef,
  ReadinessInfo,
  StudyResult,
  UsageSummary,
  VaultNoteDetail,
  VaultNoteSummary,
} from "./types";

const rawApiUrl = import.meta.env.VITE_API_URL?.trim();
export const API_URL = (rawApiUrl || "http://127.0.0.1:8000").replace(/\/+$/, "");

const TOKEN_STORAGE_KEY = "qorvex_access_token";

export function getStoredToken(): string | null {
  try {
    return window.localStorage.getItem(TOKEN_STORAGE_KEY);
  } catch {
    return null;
  }
}

export function setStoredToken(token: string | null): void {
  try {
    if (token) {
      window.localStorage.setItem(TOKEN_STORAGE_KEY, token);
    } else {
      window.localStorage.removeItem(TOKEN_STORAGE_KEY);
    }
  } catch {
    // Ignore storage restriction errors.
  }
}

function authHeaders(extra?: Record<string, string>): Record<string, string> {
  const token = getStoredToken();
  const headers: Record<string, string> = { ...(extra || {}) };
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }
  return headers;
}

async function parseErrorDetail(response: Response, fallback: string): Promise<string> {
  try {
    const data = await response.json();
    if (typeof data?.detail === "string" && data.detail.trim()) {
      return data.detail;
    }
  } catch {
    // Ignore non-JSON error payloads.
  }
  return fallback;
}

async function requestJson<T>(
  path: string,
  init: RequestInit = {},
  fallbackError = "Request failed."
): Promise<T> {
  const response = await fetch(`${API_URL}${path}`, {
    ...init,
    headers: authHeaders(init.headers as Record<string, string> | undefined),
  });
  if (!response.ok) {
    if (response.status === 401) {
      setStoredToken(null);
    }
    throw new Error(await parseErrorDetail(response, fallbackError));
  }
  return response.json() as Promise<T>;
}

// ---------- Health & Catalog ----------

export function fetchReadiness(): Promise<ReadinessInfo> {
  return requestJson<ReadinessInfo>("/api/ready", {}, "Failed to check backend readiness.");
}

export async function fetchProviders(): Promise<string[]> {
  const data = await requestJson<{ providers: string[] }>(
    "/api/providers",
    {},
    "Could not retrieve providers."
  );
  return data.providers || [];
}

export function fetchCatalog(): Promise<{ providers: ProviderDef[]; models: ModelEntry[] }> {
  return requestJson<{ providers: ProviderDef[]; models: ModelEntry[] }>(
    "/api/catalog",
    {},
    "Could not retrieve model catalog."
  );
}

// ---------- Auth ----------

export function registerAccount(payload: {
  email: string;
  password: string;
  display_name?: string;
}): Promise<{
  user: AuthUser;
  access_token: string | null;
  requires_email_confirmation: boolean;
}> {
  return requestJson("/api/auth/register", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  }, "Registration failed.");
}

export function loginAccount(payload: {
  email: string;
  password: string;
}): Promise<{ access_token: string; user: AuthUser }> {
  return requestJson("/api/auth/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  }, "Sign in failed.");
}

export function recoverAccount(email: string): Promise<{ message: string }> {
  return requestJson("/api/auth/recover", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email }),
  }, "Password recovery failed.");
}

export function fetchMe(): Promise<AuthUser> {
  return requestJson<AuthUser>("/api/auth/me", {}, "Session expired.");
}

export async function logoutAccount(): Promise<void> {
  try {
    await requestJson("/api/auth/logout", { method: "POST" });
  } finally {
    setStoredToken(null);
  }
}

export function deleteAccountData(): Promise<{ message: string }> {
  return requestJson("/api/auth/account-data", { method: "DELETE" }, "Failed to delete user data.");
}

// ---------- Conversations & Chat ----------

export async function fetchConversations(
  query = "",
  includeArchived = false
): Promise<Conversation[]> {
  const params = new URLSearchParams();
  if (query.trim()) params.set("q", query.trim());
  if (includeArchived) params.set("include_archived", "true");
  const qs = params.toString() ? `?${params.toString()}` : "";
  const data = await requestJson<{ conversations: Conversation[] }>(
    `/api/conversations${qs}`,
    {},
    "Could not retrieve conversation history."
  );
  return data.conversations || [];
}

export async function fetchConversationDetail(
  conversationId: string
): Promise<ConversationDetail> {
  const data = await requestJson<{
    conversation: Conversation;
    messages: Array<{
      id: string;
      role: "user" | "assistant";
      content: string;
      provider?: string | null;
      model_id?: string | null;
      cost_classification?: string | null;
    }>;
  }>(`/api/conversations/${conversationId}`, {}, "Could not open conversation.");

  const messages: ChatMessage[] = (data.messages || []).map((item) => ({
    id: item.id,
    role: item.role,
    content: item.content,
    provider: item.provider || undefined,
    model_id: item.model_id || undefined,
    cost_classification: item.cost_classification || undefined,
  }));
  return { conversation: data.conversation, messages };
}

export function updateConversationApi(
  conversationId: string,
  payload: {
    title?: string;
    archived?: boolean;
    project_id?: string | null;
    active_provider?: string;
    active_model?: string;
  }
): Promise<Conversation> {
  return requestJson<Conversation>(
    `/api/conversations/${conversationId}`,
    {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    },
    "Could not update conversation."
  );
}

export function deleteConversationApi(conversationId: string): Promise<void> {
  return requestJson<void>(
    `/api/conversations/${conversationId}`,
    { method: "DELETE" },
    "Could not delete conversation."
  );
}

export type StreamFrame = {
  kind: "delta" | "switch" | "interrupted" | "done" | "error";
  text?: string;
  provider?: string;
  model_id?: string;
  notice?: string;
  detail?: string;
  cost_classification?: string;
  partial_preserved?: boolean;
  conversation_id?: string;
};

export async function streamChatMessage(
  payload: {
    message: string;
    provider: string;
    model_id?: string;
    conversation_id: string | null;
    project_id?: string | null;
  },
  onFrame: (frame: StreamFrame) => void
): Promise<void> {
  const response = await fetch(`${API_URL}/api/chat/stream`, {
    method: "POST",
    headers: authHeaders({ "Content-Type": "application/json" }),
    body: JSON.stringify(payload),
  });

  if (!response.ok || !response.body) {
    if (response.status === 401) setStoredToken(null);
    throw new Error(await parseErrorDetail(response, "Streaming request failed."));
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const lines = buffer.split("\n");
    buffer = lines.pop() || "";

    for (const line of lines) {
      const trimmed = line.trim();
      if (!trimmed.startsWith("data:")) continue;
      const jsonStr = trimmed.slice(5).trim();
      if (!jsonStr) continue;
      try {
        onFrame(JSON.parse(jsonStr) as StreamFrame);
      } catch {
        // Ignore malformed SSE lines.
      }
    }
  }
}

// ---------- Settings, Failover & Usage ----------

export function fetchFailoverSettings(): Promise<FailoverSettings> {
  return requestJson("/api/settings/failover", {}, "Could not load failover settings.");
}

export function updateFailoverSettings(
  payload: Partial<FailoverSettings>
): Promise<FailoverSettings> {
  return requestJson("/api/settings/failover", {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  }, "Could not save failover settings.");
}

export function fetchPrivacySettings(): Promise<PrivacySettings> {
  return requestJson("/api/settings/privacy", {}, "Could not load privacy settings.");
}

export function updatePrivacySettings(
  payload: Partial<PrivacySettings>
): Promise<PrivacySettings> {
  return requestJson("/api/settings/privacy", {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  }, "Could not save privacy settings.");
}

export async function fetchFailoverEvents(): Promise<FailoverEvent[]> {
  const data = await requestJson<{ events: FailoverEvent[] }>(
    "/api/failover/events",
    {},
    "Could not load failover events."
  );
  return data.events || [];
}

export function fetchUsage(): Promise<UsageSummary> {
  return requestJson("/api/usage", {}, "Could not load usage.");
}

// ---------- Projects, Memory & Obsidian Vault ----------

export async function fetchProjects(): Promise<ProjectItem[]> {
  const data = await requestJson<{ projects: ProjectItem[] }>(
    "/api/projects",
    {},
    "Could not load projects."
  );
  return data.projects || [];
}

export function createProjectApi(name: string, description: string): Promise<ProjectItem> {
  return requestJson("/api/projects", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name, description }),
  }, "Could not create project.");
}

export function deleteProjectApi(projectId: string): Promise<void> {
  return requestJson(`/api/projects/${projectId}`, { method: "DELETE" }, "Could not delete project.");
}

export async function fetchMemories(): Promise<MemoryItem[]> {
  const data = await requestJson<{ memories: MemoryItem[] }>(
    "/api/memories",
    {},
    "Could not load memories."
  );
  return data.memories || [];
}

export function createMemoryApi(payload: {
  scope: "global" | "project" | "procedure" | "decision";
  title: string;
  content: string;
  project_id?: string | null;
  status?: "candidate" | "approved" | "rejected";
}): Promise<MemoryItem> {
  return requestJson("/api/memories", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  }, "Could not create memory.");
}

export function updateMemoryApi(
  memoryId: string,
  payload: { title?: string; content?: string; status?: "candidate" | "approved" | "rejected" }
): Promise<MemoryItem> {
  return requestJson(`/api/memories/${memoryId}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  }, "Could not update memory.");
}

export function deleteMemoryApi(memoryId: string): Promise<void> {
  return requestJson(`/api/memories/${memoryId}`, { method: "DELETE" }, "Could not delete memory.");
}

export async function fetchVaultNotes(query = ""): Promise<VaultNoteSummary[]> {
  const qs = query.trim() ? `?q=${encodeURIComponent(query.trim())}` : "";
  const data = await requestJson<{ notes: VaultNoteSummary[] }>(
    `/api/vault/notes${qs}`,
    {},
    "Could not load Obsidian vault notes."
  );
  return data.notes || [];
}

export function fetchVaultNoteDetail(slug: string): Promise<VaultNoteDetail> {
  return requestJson(`/api/vault/notes/${encodeURIComponent(slug)}`, {}, "Could not open note.");
}

// ---------- Document Intelligence ----------

export async function uploadDocumentApi(
  file: File,
  confidential: boolean,
  projectId: string | null
): Promise<DocumentRecord> {
  const formData = new FormData();
  formData.append("file", file);
  formData.append("confidential", String(confidential));
  if (projectId) formData.append("project_id", projectId);

  const response = await fetch(`${API_URL}/api/documents/upload`, {
    method: "POST",
    headers: authHeaders(),
    body: formData,
  });
  if (!response.ok) {
    throw new Error(await parseErrorDetail(response, "Document upload failed."));
  }
  return response.json() as Promise<DocumentRecord>;
}

export async function fetchDocuments(): Promise<DocumentRecord[]> {
  const data = await requestJson<{ documents: DocumentRecord[] }>(
    "/api/documents",
    {},
    "Could not load documents."
  );
  return data.documents || [];
}

export function deleteDocumentApi(documentId: string): Promise<void> {
  return requestJson(`/api/documents/${documentId}`, { method: "DELETE" }, "Could not delete document.");
}

export function analyzeDocumentDataApi(documentId: string): Promise<Record<string, unknown>> {
  return requestJson(
    `/api/documents/${documentId}/analyze-data`,
    { method: "POST" },
    "Data analysis failed."
  );
}

export function generateStudyApi(
  documentId: string,
  payload: { mode: string; use_ai: boolean; model_id?: string }
): Promise<StudyResult> {
  return requestJson(
    `/api/documents/${documentId}/generate-study`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    },
    "Study material generation failed."
  );
}

export function exportDocumentApi(
  documentId: string,
  payload: {
    format: "pdf" | "docx" | "xlsx" | "csv" | "pptx" | "md" | "txt";
    title: string;
    content: string;
    structured_data?: Array<Record<string, unknown>>;
  }
): Promise<GeneratedFileRecord> {
  return requestJson(
    `/api/documents/${documentId}/export`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    },
    "Document export failed."
  );
}

export async function fetchGeneratedFiles(): Promise<GeneratedFileRecord[]> {
  const data = await requestJson<{ files: GeneratedFileRecord[] }>(
    "/api/generated-files",
    {},
    "Could not load generated files."
  );
  return data.files || [];
}

export async function downloadGeneratedFileBlob(downloadUrl: string, fallbackName: string): Promise<void> {
  const response = await fetch(`${API_URL}${downloadUrl}`, {
    headers: authHeaders(),
  });
  if (!response.ok) {
    throw new Error(await parseErrorDetail(response, "Download failed."));
  }
  const blob = await response.blob();
  const objectUrl = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = objectUrl;
  anchor.download = fallbackName;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  URL.revokeObjectURL(objectUrl);
}

export function submitFeedbackApi(category: string, message: string): Promise<Record<string, unknown>> {
  return requestJson("/api/feedback", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ category, message }),
  }, "Could not submit feedback.");
}
