export type UserRole = "admin" | "user";
export type AuthSource = "local" | "ad";

export interface UserProfile {
  id: string;
  username: string;
  full_name: string;
  email: string | null;
  role: UserRole;
  auth_source: AuthSource;
  preferred_locale: "az" | "en" | "ru";
  transfer_code?: string | null;
  is_active: boolean;
  created_at: string;
  last_login_at: string | null;
}

export interface JobOut {
  id: string;
  tool: string;
  status: "queued" | "processing" | "completed" | "failed";
  queue_position: number | null;
  active_global_jobs: number | null;
  max_global_concurrency: number | null;
  input_file_count: number;
  input_total_bytes: number;
  output_document_id: string | null;
  error_message: string | null;
  created_at: string;
  started_at: string | null;
  completed_at: string | null;
}

export interface DocumentOut {
  id: string;
  job_id: string | null;
  tool: string;
  display_name: string;
  mime_type: string;
  size_bytes: number;
  page_count: number | null;
  created_at: string;
  expires_at: string;
  save_to_storage?: boolean;
  file_available?: boolean;
}

export interface DocumentListResponse {
  items: DocumentOut[];
  total_bytes: number;
  max_bytes: number;
  max_documents: number;
}

export interface SystemStatusResponse {
  active_jobs: number;
  queued_jobs: number;
  max_global_concurrency: number;
  max_user_concurrency: number;
  ad_enabled: boolean;
  auth_mode: string;
  total_users: number;
  total_documents: number;
}

export interface RuntimeSettingsValues {
  max_global_concurrency: number;
  max_user_concurrency: number;
  max_upload_mb: number;
  max_request_mb: number;
  max_pdf_pages: number;
  max_transfer_mb: number;
  max_transfer_hours: number;
  user_max_documents: number;
  user_max_storage_mb: number;
  user_doc_retention_days: number;
  login_rate_limit_attempts: number;
  login_rate_limit_window_seconds: number;
  jwt_access_expire_minutes: number;
  audit_log_retention_days: number;
}

export interface RuntimeSettingsResponse {
  values: RuntimeSettingsValues;
  defaults: RuntimeSettingsValues;
  overridden_keys: string[];
  updated_at: string | null;
  updated_by: string | null;
}

export interface AuditEntry {
  ts: string;
  event: string;
  status: string;
  username: string | null;
  role: string | null;
  auth_source: string | null;
  ip: string | null;
  tool: string | null;
  job_id: string | null;
  input_files: number | null;
  input_bytes: number | null;
  output_bytes: number | null;
  duration_ms: number | null;
  error: string | null;
}

export interface AuditLogQueryResponse {
  available_dates: string[];
  entries: AuditEntry[];
}

export interface TransferOut {
  id: string;
  display_name: string;
  size_bytes: number;
  sha256: string;
  has_password: boolean;
  require_auth: boolean;
  max_downloads: number;
  download_count: number;
  note: string | null;
  is_revoked: boolean;
  created_at: string;
  expires_at: string;
  file_available?: boolean;
}

export interface TransferCreatedResponse extends TransferOut {
  share_token: string;
}

export interface TransferPublicInfo {
  display_name: string;
  size_bytes: number;
  has_password: boolean;
  require_auth: boolean;
  remaining_downloads: number;
  note: string | null;
  expires_at: string;
  sender_name: string;
}

export interface DocumentPreviewMeta {
  id: string;
  display_name: string;
  mime_type: string;
  size_bytes: number;
  page_count: number | null;
  kind: "pdf" | "image" | "text" | "zip" | "binary";
  encrypted: boolean;
  preview_pages: number;
  text_excerpt: string | null;
  zip_entries: { name: string; size_bytes: number }[];
}

export interface InspectedPdfItem {
  name: string;
  page_count: number;
  encrypted: boolean;
}

export interface EditorSessionPage {
  page: number;
  width: number;
  height: number;
  rotation: number;
}

export interface EditorSessionResponse {
  session_id: string;
  filename: string;
  size_bytes: number;
  page_count: number;
  pages: EditorSessionPage[];
}

export type DirectTransferStatus =
  | "pending_approval"
  | "accepted"
  | "uploading"
  | "ready"
  | "completed"
  | "rejected"
  | "cancelled"
  | "expired";

export interface DirectTransferOut {
  id: string;
  direction: "incoming" | "outgoing";
  peer_username: string;
  peer_full_name: string;
  peer_code: string;
  display_name: string;
  declared_bytes: number;
  note: string | null;
  status: DirectTransferStatus;
  created_at: string;
  updated_at: string;
  expires_at: string;
}

export interface DirectTransferFeedResponse {
  my_code: string;
  incoming: DirectTransferOut[];
  outgoing: DirectTransferOut[];
  pending_incoming_count: number;
}

export type FeedbackCategory = "bug" | "suggestion" | "complaint";
export type FeedbackPriority = "low" | "medium" | "high";
export type FeedbackStatus = "open" | "in_progress" | "resolved" | "closed";

export interface FeedbackConfigResponse {
  feedback_email: string;
  default_email: string;
  updated_at: string | null;
  updated_by: string | null;
}

export interface FeedbackTicketOut {
  id: string;
  ticket_number: string;
  author_id: string;
  author_username: string;
  author_full_name: string;
  author_email: string | null;
  category: FeedbackCategory;
  priority: FeedbackPriority;
  subject: string;
  message: string;
  page_context: string | null;
  status: FeedbackStatus;
  admin_reply: string | null;
  handled_by: string | null;
  created_at: string;
  updated_at: string;
  resolved_at: string | null;
}

export interface FeedbackTicketListResponse {
  items: FeedbackTicketOut[];
  total_count: number;
  open_count: number;
  in_progress_count: number;
  resolved_count: number;
}
