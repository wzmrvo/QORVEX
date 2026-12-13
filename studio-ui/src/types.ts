export type NavSection = "chat" | "documents" | "knowledge" | "models" | "settings";

export type ApiStatus = "Checking" | "Online" | "Offline";

export type AuthUser = {
  user_id: string;
  email: string;
  created_at?: string | null;
  beta_notice?: string;
};

export type Conversation = {
  id: string;
  title: string;
  project_id?: string | null;
  active_provider?: string | null;
  active_model?: string | null;
  archived?: boolean;
  created_at: string;
  updated_at: string;
};

export type ChatMessage = {
  id: string;
  role: "user" | "assistant";
  content: string;
  provider?: string;
  model_id?: string | null;
  cost_classification?: string | null;
};

export type ConversationDetail = {
  conversation: Conversation;
  messages: ChatMessage[];
};

export type NoticeState = {
  tone: "info" | "error" | "success";
  text: string;
} | null;

export type ProviderDef = {
  provider: "openai" | "anthropic" | "gemini";
  display_name: string;
  env_var: string;
  docs_url: string;
  discovery_supported: boolean;
  free_tier_available: boolean;
  billing_summary: string;
};

export type ModelEntry = {
  provider: "openai" | "anthropic" | "gemini";
  family: string;
  model_id: string;
  display_name: string;
  stability: "stable" | "preview";
  context_window: number;
  max_output_tokens: number;
  capabilities: {
    streaming: boolean;
    tools: boolean;
    structured_output: boolean;
    vision: boolean;
    reasoning: boolean;
    coding: boolean;
  };
  cost_classification: "FREE" | "PAID" | "UNKNOWN";
  free_tier_eligible: boolean;
  free_tier_data_use_warning: string | null;
  billing_note: string;
  verified_at: string;
  access_status: string;
  status_reason: string;
};

export type FailoverSettings = {
  enabled: boolean;
  allow_cross_provider: boolean;
  allow_paid_fallback: boolean;
  preferred_providers: Array<"openai" | "anthropic" | "gemini">;
  preferred_models: string[];
  min_capabilities: string[];
  max_transient_retries: number;
};

export type PrivacySettings = {
  allow_paid_requests: boolean;
  allow_unverified_free: boolean;
  send_vault_context: boolean;
};

export type FailoverEvent = {
  event_id: string;
  conversation_id: string;
  original_provider: string;
  original_model: string;
  replacement_provider: string | null;
  replacement_model: string | null;
  failure_class: string;
  failed_at: string;
  retry_attempts: number;
  fallback_decision: string;
  cost_classification: string;
  execution_result: string;
  user_notice: string;
};

export type ProjectItem = {
  id: string;
  name: string;
  description: string;
  created_at: string;
};

export type MemoryItem = {
  id: string;
  scope: "global" | "project" | "procedure" | "decision";
  project_id: string | null;
  title: string;
  content: string;
  status: "candidate" | "approved" | "rejected";
  source: string;
  updated_at: string;
};

export type VaultNoteSummary = {
  slug: string;
  title: string;
  relative_path: string;
  folder: string;
  tags: string[];
  wikilinks: string[];
  backlinks: string[];
};

export type VaultNoteDetail = VaultNoteSummary & {
  frontmatter: Record<string, unknown>;
  content: string;
};

export type DocumentRecord = {
  id: string;
  project_id: string | null;
  filename: string;
  extension: string;
  mime_type: string;
  size_bytes: number;
  confidential: boolean;
  status: string;
  extracted_text: string;
  tables: Array<{ name: string; headers: string[]; rows: unknown[][] }>;
  metadata: Record<string, unknown>;
  warnings: string[];
  created_at: string;
};

export type GeneratedFileRecord = {
  id: string;
  document_id: string | null;
  title: string;
  format: string;
  size_bytes: number;
  revision: number;
  created_at: string;
  download_url: string;
};

export type StudyResult = {
  title: string;
  mode: string;
  generation_mode: string;
  markdown: string;
  structured_items: Array<Record<string, unknown>>;
  warnings: string[];
};

export type UsageSummary = {
  total_requests: number;
  total_input_tokens: number;
  total_output_tokens: number;
  records: Array<{
    provider: string;
    model_id: string;
    cost_classification: string;
    input_tokens: number;
    output_tokens: number;
    created_at: string;
  }>;
};

export type ReadinessInfo = {
  status: string;
  auth_configured: boolean;
  providers: Record<string, { configured: boolean; free_tier_available: boolean }>;
  deferred: string[];
};
