export type NavSection =
  | "chat"
  | "projects"
  | "knowledge"
  | "skills"
  | "plugins"
  | "connectors"
  | "models"
  | "settings";
export type SettingsTab = "keys" | "models" | "account";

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
  routed_via?: string | null;
  cost_classification?: string | null;
  created_at?: string | null;
  stopped?: boolean;
};

export type ConversationDetail = {
  conversation: Conversation;
  messages: ChatMessage[];
};

export type NoticeState = {
  tone: "info" | "error" | "success";
  text: string;
} | null;

export type ProviderId = "openai" | "anthropic" | "gemini" | "freellmapi";

export type ProviderDef = {
  provider: ProviderId;
  display_name: string;
  env_var: string;
  docs_url: string;
  discovery_supported: boolean;
  free_tier_available: boolean;
  billing_summary: string;
};

export type ModelEntry = {
  provider: ProviderId;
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
  dimensions?: {
    model_exists: boolean;
    account_has_access: boolean | null;
    free_entitlement: boolean | null;
    auth_valid: boolean | null;
    operational: boolean | null;
  };
  status_reason: string;
};

export type FailoverSettings = {
  enabled: boolean;
  allow_cross_provider: boolean;
  allow_paid_fallback: boolean;
  preferred_providers: ProviderId[];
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
  workspace_path: string;
  instructions: string;
  archived?: boolean;
  pinned?: boolean;
  template?: string;
  project_type?: string;
  last_opened_at?: string;
  updated_at?: string;
  created_at: string;
};

export type ProjectTemplateItem = {
  id: string;
  name: string;
  description: string;
  default_instructions: string;
};

export type FolderInspectResult = {
  workspace_path: string;
  suggested_name: string;
  project_type: string;
  config_files: string[];
  skipped_dirs: string[];
  file_count: number;
  dir_count: number;
  entries: WorkspaceFileEntry[];
};

export type ZipInspectResult = {
  file_count: number;
  total_size_bytes: number;
  project_type: string;
  config_files: string[];
  skipped_items: string[];
  sample_files: string[];
};

export type SkillCatalogItem = {
  slug: string;
  name: string;
  description: string;
  instructions: string;
  supported_tasks: string[];
  required_tools: string[];
  applicable_agents: string[];
  source: string;
  scripts_detected: boolean;
  path?: string;
};

export type SkillItem = SkillCatalogItem & {
  id: string;
  scope: "global" | "project";
  project_id: string | null;
  enabled: boolean;
  created_at: string;
  updated_at: string;
};

export type SkillInspectResult = SkillCatalogItem & {
  script_files: string[];
  executable: boolean;
  warning: string | null;
};

export type PluginToolSpec = {
  name: string;
  description: string;
  permission: string;
};

export type PluginCatalogItem = {
  slug: string;
  name: string;
  version: string;
  author: string;
  description: string;
  required_permissions: string[];
  sensitive_permissions: string[];
  dependencies: string[];
  tools: PluginToolSpec[];
  source: string;
};

export type PluginItem = PluginCatalogItem & {
  id: string;
  approved_permissions: string[];
  config: Record<string, unknown>;
  enabled: boolean;
  trusted: boolean;
  created_at: string;
  updated_at: string;
};

export type PluginInspectResult = PluginCatalogItem & {
  code_files_detected: string[];
  requires_trust_approval: boolean;
  warning: string | null;
};

export type ConnectorActionSpec = {
  name: string;
  description: string;
  mutating: boolean;
};

export type ConnectorCatalogItem = {
  slug: string;
  name: string;
  connector_type: string;
  auth_type: string;
  default_endpoint: string;
  description: string;
  default_scopes: string[];
  actions: ConnectorActionSpec[];
};

export type ConnectorItem = {
  id: string;
  slug: string;
  name: string;
  connector_type: string;
  auth_type: string;
  endpoint_url: string;
  scopes: string[];
  approved_actions: string[];
  available_tools: ConnectorActionSpec[];
  enabled: boolean;
  status: string;
  last_verified_at: string;
  status_message: string;
  credential_configured: boolean;
  masked_hint: string | null;
  created_at: string;
  updated_at: string;
};

export type CapabilityAuditEntry = {
  id: string;
  capability_kind: string;
  capability_id: string;
  action: string;
  status: string;
  detail: string;
  project_id: string | null;
  created_at: string;
};

export type WorkspaceFileEntry = {
  name: string;
  relative_path: string;
  kind: "dir" | "file";
  size_bytes: number;
  depth: number;
};

export type WorkspaceFileContent = {
  relative_path: string;
  content: string;
  size_bytes: number;
  line_count: number;
};

export type WorkspaceDiffResult = {
  relative_path: string;
  exists: boolean;
  has_changes: boolean;
  diff: string;
};

export type ProviderKeyStatus = {
  provider: ProviderId;
  env_var: string;
  configured: boolean;
  masked_hint: string | null;
};

export type MemoryScope = "global" | "shared" | "project" | "procedure" | "decision";

export type MemoryItem = {
  id: string;
  scope: MemoryScope;
  project_id: string | null;
  title: string;
  content: string;
  category?: string;
  tags?: string[];
  status: "candidate" | "approved" | "rejected";
  source: string;
  created_at?: string;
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
  frontmatter?: Record<string, unknown>;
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

export type ProviderVerificationState =
  | "UNCONFIGURED"
  | "AUTH_FAILED"
  | "API_REACHABLE"
  | "MODEL_LISTED"
  | "FREE_TIER_UNVERIFIED"
  | "FREE_AVAILABLE"
  | "FREE_QUOTA_EXHAUSTED"
  | "PAID_REQUIRED"
  | "REGION_UNAVAILABLE"
  | "PROVIDER_UNAVAILABLE";

export type VerifiedGeminiModel = {
  model_id: string;
  raw_name: string;
  display_name: string;
  description: string;
  supported_generation_methods: string[];
  supports_generate_content: boolean;
  input_token_limit: number | null;
  output_token_limit: number | null;
  version: string | null;
};

export type ProviderVerificationResult = {
  provider: ProviderId;
  provider_display_name: string;
  endpoint: string;
  state: ProviderVerificationState;
  http_status: number | null;
  api_key_configured: boolean;
  api_key_recognized: boolean | null;
  api_connection: string;
  model_catalog_retrieved: boolean;
  total_models_returned: number;
  available_generation_models: VerifiedGeminiModel[];
  non_generation_model_count: number;
  free_tier_eligibility: string;
  quota_status: string;
  generation_tested: boolean;
  generation_status: string;
  paid_billing_status: string;
  spending_authorization: string;
  rate_limits_dashboard_url: string;
  last_verified_at: string | null;
  checked_at: string;
  message: string;
};

export type GeminiVerificationSnapshot = {
  configured: boolean;
  spending_authorization: string;
  rate_limits_dashboard_url: string;
  verification: ProviderVerificationResult | null;
};

export type FreeLLMAPIConfig = {
  enabled: boolean;
  base_url: string;
  configured: boolean;
  masked_hint: string | null;
  dashboard_url: string;
  last_verified_at: string | null;
  spending_authorization?: string;
  verification: ProviderVerificationResult | null;
};
