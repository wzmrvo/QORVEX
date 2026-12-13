import type {
  AuthUser,
  CapabilityAuditEntry,
  ChatMessage,
  ConnectorCatalogItem,
  ConnectorItem,
  Conversation,
  ConversationDetail,
  DocumentRecord,
  FailoverEvent,
  FailoverSettings,
  FolderInspectResult,
  FreeLLMAPIConfig,
  GeminiVerificationSnapshot,
  GeneratedFileRecord,
  MemoryItem,
  MemoryScope,
  ModelEntry,
  PluginCatalogItem,
  PluginInspectResult,
  PluginItem,
  PrivacySettings,
  ProjectItem,
  ProjectTemplateItem,
  ProviderDef,
  ProviderId,
  ProviderKeyStatus,
  ProviderVerificationResult,
  ReadinessInfo,
  SkillCatalogItem,
  SkillInspectResult,
  SkillItem,
  StudyResult,
  UsageSummary,
  VaultNoteDetail,
  VaultNoteSummary,
  WorkspaceDiffResult,
  WorkspaceFileContent,
  WorkspaceFileEntry,
  ZipInspectResult,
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

export function fetchGeminiVerificationApi(): Promise<GeminiVerificationSnapshot> {
  return requestJson<GeminiVerificationSnapshot>(
    "/api/providers/gemini/verification",
    {},
    "Could not load Google Gemini verification status."
  );
}

export function verifyGeminiProviderApi(): Promise<ProviderVerificationResult> {
  return requestJson<ProviderVerificationResult>(
    "/api/providers/gemini/verify",
    { method: "POST" },
    "Could not verify Google Gemini provider."
  );
}

export function verifyProviderApi(
  provider: ProviderId
): Promise<ProviderVerificationResult> {
  return requestJson<ProviderVerificationResult>(
    `/api/providers/${provider}/verify`,
    { method: "POST" },
    `Could not verify ${provider} provider.`
  );
}

export function fetchFreeLLMAPIConfigApi(): Promise<FreeLLMAPIConfig> {
  return requestJson<FreeLLMAPIConfig>(
    "/api/providers/freellmapi/config",
    {},
    "Could not load FreeLLMAPI configuration."
  );
}

export function saveFreeLLMAPIConfigApi(payload: {
  enabled?: boolean;
  base_url?: string;
  api_key?: string;
  clear_key?: boolean;
}): Promise<FreeLLMAPIConfig> {
  return requestJson<FreeLLMAPIConfig>(
    "/api/providers/freellmapi/config",
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    },
    "Could not save FreeLLMAPI configuration."
  );
}

export function verifyFreeLLMAPIProviderApi(): Promise<ProviderVerificationResult> {
  return requestJson<ProviderVerificationResult>(
    "/api/providers/freellmapi/verify",
    { method: "POST" },
    "Could not verify FreeLLMAPI connection."
  );
}

export function discoverFreeLLMAPIModelsApi(readyOnly = false): Promise<ProviderVerificationResult> {
  const qs = readyOnly ? "?ready_only=true" : "";
  return requestJson<ProviderVerificationResult>(
    `/api/providers/freellmapi/discover${qs}`,
    { method: "POST" },
    "Could not discover FreeLLMAPI models."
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
  includeArchived = false,
  projectId: string | null = null,
  personalOnly = false
): Promise<Conversation[]> {
  const params = new URLSearchParams();
  if (query.trim()) params.set("q", query.trim());
  if (includeArchived) params.set("include_archived", "true");
  if (projectId) {
    params.set("project_id", projectId);
  } else if (personalOnly) {
    params.set("personal_only", "true");
  }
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
      created_at?: string | null;
    }>;
  }>(`/api/conversations/${conversationId}`, {}, "Could not open conversation.");

  const messages: ChatMessage[] = (data.messages || []).map((item) => ({
    id: item.id,
    role: item.role,
    content: item.content,
    provider: item.provider || undefined,
    model_id: item.model_id || undefined,
    cost_classification: item.cost_classification || undefined,
    created_at: item.created_at || null,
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

export function truncateConversationApi(
  conversationId: string,
  messageId: string
): Promise<{ conversation_id: string; deleted_count: number }> {
  return requestJson(
    `/api/conversations/${conversationId}/truncate`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message_id: messageId }),
    },
    "Could not update conversation history."
  );
}

export function cancelChatStreamApi(
  streamId: string
): Promise<{ cancelled: boolean; stream_id: string }> {
  return requestJson(
    `/api/chat/stream/${encodeURIComponent(streamId)}/cancel`,
    { method: "POST" },
    "Could not stop generation."
  );
}

export type StreamFrame = {
  kind: "start" | "delta" | "switch" | "interrupted" | "cancelled" | "done" | "error";
  stream_id?: string;
  text?: string;
  provider?: string;
  model_id?: string;
  routed_via?: string | null;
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
    document_ids?: string[];
    workspace_files?: string[];
    active_skill_ids?: string[];
  },
  onFrame: (frame: StreamFrame) => void,
  signal?: AbortSignal
): Promise<void> {
  const response = await fetch(`${API_URL}/api/chat/stream`, {
    method: "POST",
    headers: authHeaders({ "Content-Type": "application/json" }),
    body: JSON.stringify(payload),
    signal,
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

export async function fetchProjects(includeArchived = false): Promise<ProjectItem[]> {
  const qs = includeArchived ? "?include_archived=true" : "";
  const data = await requestJson<{ projects: ProjectItem[] }>(
    `/api/projects${qs}`,
    {},
    "Could not load projects."
  );
  return data.projects || [];
}

export function createProjectApi(
  name: string,
  description: string,
  workspacePath = "",
  instructions = "",
  template = "blank",
  pinned = false
): Promise<ProjectItem> {
  return requestJson("/api/projects", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      name,
      description,
      workspace_path: workspacePath,
      instructions,
      template,
      pinned,
    }),
  }, "Could not create project.");
}

export function updateProjectApi(
  projectId: string,
  payload: {
    name?: string;
    description?: string;
    workspace_path?: string;
    instructions?: string;
    archived?: boolean;
    pinned?: boolean;
    project_type?: string;
  }
): Promise<ProjectItem> {
  return requestJson(`/api/projects/${projectId}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  }, "Could not update project.");
}

export async function fetchProjectTemplatesApi(): Promise<ProjectTemplateItem[]> {
  const data = await requestJson<{ templates: ProjectTemplateItem[] }>(
    "/api/projects/templates",
    {},
    "Could not load project templates."
  );
  return data.templates || [];
}

export function openProjectApi(projectId: string): Promise<ProjectItem> {
  return requestJson(`/api/projects/${projectId}/open`, { method: "POST" }, "Could not open project.");
}

export function inspectWorkspaceFolderApi(path: string): Promise<FolderInspectResult> {
  return requestJson("/api/workspace/inspect-folder", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ path }),
  }, "Could not inspect folder.");
}

export async function inspectProjectZipApi(file: File): Promise<ZipInspectResult> {
  const formData = new FormData();
  formData.append("file", file);
  const response = await fetch(`${API_URL}/api/projects/import-zip/inspect`, {
    method: "POST",
    headers: authHeaders(),
    body: formData,
  });
  if (!response.ok) {
    throw new Error(await parseErrorDetail(response, "Could not inspect project ZIP."));
  }
  return response.json() as Promise<ZipInspectResult>;
}

export async function importProjectZipApi(
  file: File,
  name: string,
  description = "",
  instructions = ""
): Promise<{ project: ProjectItem; import_report: ZipInspectResult & { workspace_path: string } }> {
  const formData = new FormData();
  formData.append("file", file);
  formData.append("name", name);
  formData.append("description", description);
  formData.append("instructions", instructions);
  const response = await fetch(`${API_URL}/api/projects/import-zip`, {
    method: "POST",
    headers: authHeaders(),
    body: formData,
  });
  if (!response.ok) {
    throw new Error(await parseErrorDetail(response, "Could not import project ZIP."));
  }
  return response.json();
}

export function pickNativeFolderApi(): Promise<{ path: string | null; cancelled: boolean }> {
  return requestJson(
    "/api/workspace/pick-folder",
    { method: "POST" },
    "Folder picker unavailable."
  );
}

export function createWorkspaceFolderApi(
  parentPath: string,
  folderName: string
): Promise<{ path: string }> {
  return requestJson(
    "/api/workspace/create-folder",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ parent_path: parentPath, folder_name: folderName }),
    },
    "Could not create folder."
  );
}

export function saveProjectKnowledgeApi(
  projectId: string,
  title: string,
  content: string
): Promise<{ message: string; path: string }> {
  return requestJson(
    `/api/projects/${projectId}/knowledge`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ title, content }),
    },
    "Could not save knowledge note."
  );
}

export function deleteProjectApi(projectId: string): Promise<void> {
  return requestJson(`/api/projects/${projectId}`, { method: "DELETE" }, "Could not delete project.");
}

export function fetchProjectFilesApi(
  projectId: string,
  path = ""
): Promise<{ project_id: string; workspace_path: string; entries: WorkspaceFileEntry[] }> {
  const qs = path.trim() ? `?path=${encodeURIComponent(path.trim())}` : "";
  return requestJson(`/api/projects/${projectId}/files${qs}`, {}, "Could not list workspace files.");
}

export function readProjectFileApi(projectId: string, path: string): Promise<WorkspaceFileContent> {
  return requestJson(
    `/api/projects/${projectId}/file?path=${encodeURIComponent(path)}`,
    {},
    "Could not read workspace file."
  );
}

export function diffProjectFileApi(
  projectId: string,
  path: string,
  content: string
): Promise<WorkspaceDiffResult> {
  return requestJson(`/api/projects/${projectId}/file/diff`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ path, content }),
  }, "Could not compute file diff.");
}

export function writeProjectFileApi(
  projectId: string,
  path: string,
  content: string
): Promise<{ relative_path: string; size_bytes: number; diff: string; created: boolean }> {
  return requestJson(`/api/projects/${projectId}/file`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ path, content }),
  }, "Could not save workspace file.");
}

export async function fetchProviderKeysApi(): Promise<ProviderKeyStatus[]> {
  const data = await requestJson<{ keys: ProviderKeyStatus[] }>(
    "/api/providers/keys",
    {},
    "Could not load API key status."
  );
  return data.keys || [];
}

export function saveProviderKeyApi(
  provider: ProviderId,
  apiKey: string
): Promise<ProviderKeyStatus> {
  return requestJson(`/api/providers/${provider}/key`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ api_key: apiKey }),
  }, "Could not save API key.");
}

export function removeProviderKeyApi(
  provider: ProviderId
): Promise<ProviderKeyStatus> {
  return requestJson(`/api/providers/${provider}/key`, {
    method: "DELETE",
  }, "Could not remove API key.");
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
  scope: MemoryScope;
  title: string;
  content: string;
  project_id?: string | null;
  category?: string;
  tags?: string[];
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
  payload: {
    title?: string;
    content?: string;
    status?: "candidate" | "approved" | "rejected";
    scope?: MemoryScope;
    project_id?: string | null;
    category?: string;
    tags?: string[];
  }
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

// ---------- Skills, Plugins, Connectors & Capability Audit ----------

export async function fetchSkillsCatalogApi(): Promise<SkillCatalogItem[]> {
  const data = await requestJson<{ catalog: SkillCatalogItem[] }>("/api/skills/catalog", {}, "Could not load skill catalog.");
  return data.catalog || [];
}

export async function fetchSkillsApi(): Promise<SkillItem[]> {
  const data = await requestJson<{ skills: SkillItem[] }>("/api/skills", {}, "Could not load skills.");
  return data.skills || [];
}

export function createSkillApi(payload: {
  slug?: string;
  name: string;
  description: string;
  instructions: string;
  supported_tasks?: string[];
  required_tools?: string[];
  applicable_agents?: string[];
  scope?: "global" | "project";
  project_id?: string | null;
  enabled?: boolean;
  source?: string;
  scripts_detected?: boolean;
}): Promise<SkillItem> {
  return requestJson("/api/skills", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  }, "Could not save skill.");
}

export function updateSkillApi(
  skillId: string,
  payload: {
    name?: string;
    description?: string;
    instructions?: string;
    supported_tasks?: string[];
    required_tools?: string[];
    applicable_agents?: string[];
    scope?: "global" | "project";
    project_id?: string | null;
    enabled?: boolean;
  }
): Promise<SkillItem> {
  return requestJson(`/api/skills/${skillId}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  }, "Could not update skill.");
}

export function deleteSkillApi(skillId: string): Promise<void> {
  return requestJson(`/api/skills/${skillId}`, { method: "DELETE" }, "Could not remove skill.");
}

export async function inspectSkillUploadApi(file: File): Promise<SkillInspectResult> {
  const formData = new FormData();
  formData.append("file", file);
  const response = await fetch(`${API_URL}/api/skills/import/inspect`, {
    method: "POST",
    headers: authHeaders(),
    body: formData,
  });
  if (!response.ok) {
    throw new Error(await parseErrorDetail(response, "Could not inspect skill package."));
  }
  return response.json() as Promise<SkillInspectResult>;
}

export function inspectSkillFolderApi(path: string): Promise<SkillInspectResult> {
  return requestJson("/api/skills/import-folder/inspect", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ path }),
  }, "Could not inspect skill folder.");
}

export async function fetchPluginsCatalogApi(): Promise<PluginCatalogItem[]> {
  const data = await requestJson<{ catalog: PluginCatalogItem[] }>("/api/plugins/catalog", {}, "Could not load plugin catalog.");
  return data.catalog || [];
}

export async function fetchPluginsApi(): Promise<PluginItem[]> {
  const data = await requestJson<{ plugins: PluginItem[] }>("/api/plugins", {}, "Could not load installed plugins.");
  return data.plugins || [];
}

export function installPluginApi(payload: {
  slug: string;
  name: string;
  version: string;
  author: string;
  description: string;
  required_permissions: string[];
  approved_permissions: string[];
  sensitive_permissions: string[];
  dependencies: string[];
  tools: Array<{ name: string; description: string; permission: string }>;
  config?: Record<string, unknown>;
  enabled: boolean;
  trusted: boolean;
  source: string;
}): Promise<PluginItem> {
  return requestJson("/api/plugins/install", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  }, "Could not install plugin.");
}

export function updatePluginApi(
  pluginId: string,
  payload: {
    enabled?: boolean;
    trusted?: boolean;
    approved_permissions?: string[];
    config?: Record<string, unknown>;
    version?: string;
    description?: string;
  }
): Promise<PluginItem> {
  return requestJson(`/api/plugins/${pluginId}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  }, "Could not update plugin.");
}

export function deletePluginApi(pluginId: string): Promise<void> {
  return requestJson(`/api/plugins/${pluginId}`, { method: "DELETE" }, "Could not uninstall plugin.");
}

export async function inspectPluginUploadApi(file: File): Promise<PluginInspectResult> {
  const formData = new FormData();
  formData.append("file", file);
  const response = await fetch(`${API_URL}/api/plugins/import/inspect`, {
    method: "POST",
    headers: authHeaders(),
    body: formData,
  });
  if (!response.ok) {
    throw new Error(await parseErrorDetail(response, "Could not inspect plugin package."));
  }
  return response.json() as Promise<PluginInspectResult>;
}

export async function fetchConnectorsCatalogApi(): Promise<ConnectorCatalogItem[]> {
  const data = await requestJson<{ catalog: ConnectorCatalogItem[] }>("/api/connectors/catalog", {}, "Could not load connectors catalog.");
  return data.catalog || [];
}

export async function fetchConnectorsApi(): Promise<ConnectorItem[]> {
  const data = await requestJson<{ connectors: ConnectorItem[] }>("/api/connectors", {}, "Could not load connectors.");
  return data.connectors || [];
}

export function createConnectorApi(payload: {
  slug: string;
  name: string;
  connector_type: string;
  auth_type: string;
  endpoint_url?: string;
  scopes?: string[];
  approved_actions?: string[];
  available_tools?: Array<{ name: string; description: string; mutating: boolean }>;
  credential?: string;
  enabled?: boolean;
}): Promise<ConnectorItem> {
  return requestJson("/api/connectors", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  }, "Could not add connector.");
}

export function updateConnectorApi(
  connectorId: string,
  payload: {
    name?: string;
    endpoint_url?: string;
    scopes?: string[];
    approved_actions?: string[];
    credential?: string;
    clear_credential?: boolean;
    enabled?: boolean;
  }
): Promise<ConnectorItem> {
  return requestJson(`/api/connectors/${connectorId}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  }, "Could not update connector.");
}

export function verifyConnectorApi(connectorId: string): Promise<ConnectorItem> {
  return requestJson(`/api/connectors/${connectorId}/verify`, { method: "POST" }, "Could not verify connector.");
}

export function deleteConnectorApi(connectorId: string): Promise<void> {
  return requestJson(`/api/connectors/${connectorId}`, { method: "DELETE" }, "Could not disconnect connector.");
}

export async function fetchCapabilityAuditApi(): Promise<CapabilityAuditEntry[]> {
  const data = await requestJson<{ audit: CapabilityAuditEntry[] }>("/api/capabilities/audit", {}, "Could not load audit log.");
  return data.audit || [];
}
