/** TypeScript contracts matching the FastAPI MoA backend schemas & SSE events. */

export type ProviderName =
  | "openai"
  | "openai_compatible"
  | "anthropic"
  | "gemini"
  | "openrouter"
  | "groq"
  | "together"
  | "deepseek"
  | "perplexity";

export type InvestigationStatus =
  | "pending"
  | "running_panelists"
  | "aggregating"
  | "completed"
  | "failed";

export type PanelistStatus =
  | "pending"
  | "running"
  | "completed"
  | "failed"
  | "timed_out"
  | "empty";

export type AggregationStatus =
  | "pending"
  | "running"
  | "completed"
  | "failed"
  | "skipped";

export interface ModelOverride {
  label?: string | null;
  provider?: ProviderName | null;
  model?: string | null;
  base_url?: string | null;
  temperature?: number | null;
  max_tokens?: number | null;
}

export type ResponseLanguage = "en" | "hi" | "mr" | "kn";

export interface AttachmentInput {
  name: string;
  mime_type: string;
  kind: "image" | "text" | "document";
  content_base64?: string | null;
  text_content?: string | null;
}

export interface AttachmentDraft extends AttachmentInput {
  id: string;
  previewUrl?: string;
  sizeBytes?: number;
}

export interface ConversationTurn {
  role: "user" | "assistant";
  content: string;
}

export interface InvestigateRequest {
  prompt: string;
  response_language?: ResponseLanguage;
  attachments?: AttachmentInput[];
  conversation_history?: ConversationTurn[];
  panelists?: ModelOverride[];
  aggregator?: ModelOverride;
}

export interface PublicSlotConfig {
  role: "panelist" | "aggregator";
  slot_index: number;
  label: string;
  provider: ProviderName | string;
  model: string;
  temperature: number;
  max_tokens: number;
  configured: boolean;
}

export interface TokenUsage {
  prompt_tokens?: number;
  completion_tokens?: number;
  total_tokens?: number;
}

export interface PanelistResult {
  slot_index: number;
  label: string;
  provider: string;
  model: string;
  status: PanelistStatus;
  raw_response: string | null;
  latency_ms: number | null;
  token_usage: TokenUsage | null;
  error_code: string | null;
  error_message: string | null;
  started_at: string | null;
  completed_at: string | null;
}

export interface AggregationResult {
  provider: string;
  model: string;
  status: AggregationStatus;
  consensus: string[] | null;
  contradictions: string[] | null;
  unique_insights: string[] | null;
  missing_information: string[] | null;
  final_answer: string | null;
  raw_response: string | null;
  latency_ms: number | null;
  token_usage: TokenUsage | null;
  error_code: string | null;
  error_message: string | null;
  started_at: string | null;
  completed_at: string | null;
}

export interface InvestigateAcceptedResponse {
  investigation_id: string;
  status: InvestigationStatus;
  prompt: string;
  stream_url: string;
  detail_url: string;
  created_at: string;
  panelists: PublicSlotConfig[];
  aggregator: PublicSlotConfig;
}

export interface InvestigationDetail {
  id: string;
  prompt: string;
  status: InvestigationStatus;
  config_snapshot: {
    panelists?: PublicSlotConfig[];
    aggregator?: PublicSlotConfig;
    response_language?: ResponseLanguage;
    attachments?: Array<{ name: string; mime_type: string; kind: string }>;
  };
  error_message: string | null;
  created_at: string;
  updated_at: string;
  completed_at: string | null;
  panelists: PanelistResult[];
  aggregation: AggregationResult | null;
}

export interface InvestigationSummaryItem {
  id: string;
  prompt: string;
  status: InvestigationStatus;
  successful_panelists: number;
  total_panelists: number;
  has_aggregation: boolean;
  created_at: string;
  completed_at: string | null;
}

export interface InvestigationListResponse {
  items: InvestigationSummaryItem[];
  total: number;
  limit: number;
  offset: number;
}

export interface SlotHealthStatus {
  role: "panelist" | "aggregator";
  slot_index: number;
  label: string;
  provider: string;
  model: string;
  configured: boolean;
}

export interface ProviderCatalogEntry {
  provider: ProviderName | string;
  display_name: string;
  configured: boolean;
  models: string[];
}

export interface UserProfile {
  id: string;
  email: string;
  username: string;
  full_name: string | null;
  is_active: boolean;
  created_at: string;
  last_login_at: string | null;
}

export interface AuthSessionResponse {
  user: UserProfile;
  access_token: string;
  token_type: string;
  expires_at: string;
}

export interface RegisterRequest {
  email: string;
  username: string;
  password: string;
  full_name?: string;
}

export interface LoginRequest {
  identifier: string;
  password: string;
}

export interface HealthResponse {
  status: "healthy" | "degraded";
  app_name: string;
  version: string;
  database: "connected" | "error";
  timestamp: string;
  active_investigations: number;
  models: SlotHealthStatus[];
  providers?: ProviderCatalogEntry[];
}

export type SSEEventType =
  | "investigation_started"
  | "panelist_started"
  | "panelist_chunk"
  | "panelist_completed"
  | "panelist_failed"
  | "all_panelists_finished"
  | "aggregation_started"
  | "aggregation_skipped"
  | "aggregation_completed"
  | "aggregation_failed"
  | "investigation_completed"
  | "investigation_failed";

export interface SSEEnvelope<T = Record<string, unknown>> {
  id: number;
  investigation_id: string;
  event: SSEEventType;
  timestamp: string;
  data: T;
}
