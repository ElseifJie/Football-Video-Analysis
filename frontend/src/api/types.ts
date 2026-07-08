/** TypeScript types mirroring the backend Pydantic schemas. */

export type TaskStatus =
  | 'PENDING'
  | 'DISCOVERING'
  | 'QUEUED'
  | 'PROCESSING'
  | 'AGGREGATING'
  | 'SUCCEEDED'
  | 'PARTIAL_FAILED'
  | 'FAILED'
  | 'CANCELLING'
  | 'CANCELLED';

export type FileStatus =
  | 'PENDING'
  | 'TRANSCODING'
  | 'REGISTERING'
  | 'PREPROCESSING'
  | 'ANALYZING'
  | 'VALIDATING'
  | 'SUCCEEDED'
  | 'FAILED'
  | 'CANCELLED';

export interface PreviewFile {
  sequence: number;
  filename: string;
  uri: string;
  size_bytes: number;
  format: string;
}

export interface TosPreviewResponse {
  match_id: string | null;
  valid: boolean;
  files: PreviewFile[];
  errors: string[];
  warnings: string[];
}

export interface PreprocessingConfig {
  mode: 'token_budget' | 'fps';
  max_video_tokens?: number;
  min_frames?: number;
  fps?: number;
}

export interface CreateTaskRequest {
  tos_uri: string;
  prompt_template_id?: string;
  preprocessing: PreprocessingConfig;
  model_id?: string;
}

export interface TaskVideoOut {
  id: string;
  sequence: number;
  filename: string;
  source_uri: string;
  format: string;
  size_bytes: number;
  duration_ms: number | null;
  derived_uri: string | null;
  ark_file_id: string | null;
  status: FileStatus;
  progress: number;
  attempt_count: number;
  error_code: string | null;
  error_message: string | null;
  started_at: string | null;
  finished_at: string | null;
}

export interface TaskSummary {
  id: string;
  tos_uri: string;
  match_id: string | null;
  status: TaskStatus;
  progress: number;
  total_files: number;
  completed_files: number;
  failed_files: number;
  model_id: string;
  event_rule_version: string;
  preprocess_mode: string;
  prompt_name_snapshot: string | null;
  prompt_version_snapshot: number | null;
  cancel_requested: boolean;
  error_code: string | null;
  error_message: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface TaskDetail extends TaskSummary {
  idempotency_key: string | null;
  preprocess_config: Record<string, unknown> | null;
  videos: TaskVideoOut[];
}

export interface OccurrenceOut {
  video_sequence: number;
  video_filename: string;
  event_id: string;
  event_ref: string | null;
  start_time_ms: number;
  key_moment_ms: number;
  end_time_ms: number;
  start_time: string;
  key_moment: string;
  end_time: string;
  confidence: number;
  description: string;
  attributes: Record<string, unknown> | null;
  relations: Array<Record<string, unknown>>;
}

export interface SummaryRow {
  priority: string;
  event_code: string;
  name_zh: string;
  count: number;
  occurrences: OccurrenceOut[];
}

export interface TaskResultsResponse {
  task_id: string;
  match_id: string | null;
  status: TaskStatus;
  event_rule_version: string;
  completed_files: number;
  total_files: number;
  failed_files: number;
  summary: SummaryRow[];
  errors: Array<Record<string, unknown>>;
}

export interface PaginatedResponse<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
}

export interface PromptTemplateOut {
  id: string;
  name: string;
  content: string;
  version: number;
  is_default: boolean;
  created_at: string;
  updated_at: string;
}

export interface PromptTemplateCreate {
  name: string;
  content: string;
  is_default?: boolean;
}

export interface PromptTemplateUpdate {
  name: string;
  content: string;
  version: number;
}

export interface ErrorResponse {
  code: string;
  message: string;
  details: unknown;
}

// --- Match types ---

export interface MatchVideoOut {
  id: string;
  sequence: number;
  filename: string;
  original_filename: string;
  object_key: string;
  size_bytes: number;
  format: string;
  duration_ms: number | null;
  created_at: string;
}

export interface MatchSummary {
  id: string;
  match_id: string;
  bucket: string;
  prefix: string;
  video_count: number;
  total_size_bytes: number;
  status: string;
  created_at: string;
  active_task_ids: string[];
}

export interface MatchDetail extends MatchSummary {
  videos: MatchVideoOut[];
}

export interface BulkUploadResult {
  matches: MatchDetail[];
  total: number;
}

// --- Upload job (Phase B async progress tracking) ---

export type UploadJobStatus = 'QUEUED' | 'PROCESSING' | 'SUCCEEDED' | 'FAILED';
export type UploadJobPhase = 'VALIDATING' | 'SPLITTING' | 'TOS_UPLOADING' | 'DB_WRITING' | 'DONE';

export interface UploadFileProgress {
  name: string;
  size: number;
  status: string;
  progress: number;
}

export interface UploadJob {
  upload_id: string;
  status: UploadJobStatus;
  phase: UploadJobPhase;
  progress: number;
  total_files: number;
  completed_files: number;
  failed_files: number;
  total_size_bytes: number;
  started_at: string | null;
  updated_at: string | null;
  eta_seconds: number | null;
  error_code: string | null;
  error_message: string | null;
  files: UploadFileProgress[];
  match_ids: string[];
}

export interface UploadAcceptedResponse {
  upload_id: string;
  status: string;
}

export interface AnalyzeMatchRequest {
  prompt_template_id?: string;
  preprocessing_mode: string;
  max_video_tokens?: number;
  min_frames?: number;
  fps?: number;
  model_ids: string[];
}

export interface ModelOption {
  id: string;
  name: string;
}
