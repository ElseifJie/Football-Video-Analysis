/** Thin REST API client for the Football Video Analysis backend. */
import type {
  AnalyzeMatchRequest,
  CreateTaskRequest,
  ErrorResponse,
  MatchDetail,
  MatchSummary,
  ModelOption,
  PaginatedResponse,
  PromptTemplateCreate,
  PromptTemplateOut,
  PromptTemplateUpdate,
  TaskDetail,
  TaskResultsResponse,
  TaskSummary,
  TaskStatus,
  TosPreviewResponse,
  UploadAcceptedResponse,
  UploadJob,
} from './types';

const BASE = import.meta.env.VITE_API_BASE_URL || '/api/v1';

export class ApiError extends Error {
  constructor(
    public code: string,
    message: string,
    public status: number,
    public details?: unknown,
  ) {
    super(message);
    this.name = 'ApiError';
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    ...init,
    headers: { 'Content-Type': 'application/json', ...(init?.headers || {}) },
  });
  if (res.status === 204) return undefined as T;
  const body = await res.json().catch(() => null);
  if (!res.ok) {
    const err = body as ErrorResponse | null;
    throw new ApiError(
      err?.code || 'UNKNOWN',
      err?.message || res.statusText,
      res.status,
      err?.details,
    );
  }
  return body as T;
}

// --- TOS preview ---
export const previewTos = (tosUri: string): Promise<TosPreviewResponse> =>
  request<TosPreviewResponse>('/tos/preview', {
    method: 'POST',
    body: JSON.stringify({ tos_uri: tosUri }),
  });

// --- Tasks ---
export const createTask = (
  body: CreateTaskRequest,
  idempotencyKey?: string,
): Promise<TaskSummary> =>
  request<TaskSummary>('/tasks', {
    method: 'POST',
    body: JSON.stringify(body),
    headers: idempotencyKey ? { 'Idempotency-Key': idempotencyKey } : {},
  });

export const listTasks = (params: {
  status?: TaskStatus;
  keyword?: string;
  page?: number;
  page_size?: number;
}): Promise<PaginatedResponse<TaskSummary>> => {
  const q = new URLSearchParams();
  if (params.status) q.set('status', params.status);
  if (params.keyword) q.set('keyword', params.keyword);
  q.set('page', String(params.page ?? 1));
  q.set('page_size', String(params.page_size ?? 20));
  return request<PaginatedResponse<TaskSummary>>(`/tasks?${q}`);
};

export const getTask = (id: string): Promise<TaskDetail> =>
  request<TaskDetail>(`/tasks/${id}`);

export const getTaskResults = (id: string): Promise<TaskResultsResponse> =>
  request<TaskResultsResponse>(`/tasks/${id}/results`);

export const cancelTask = (id: string): Promise<TaskSummary> =>
  request<TaskSummary>(`/tasks/${id}/cancel`, { method: 'POST' });

export const retryTask = (id: string): Promise<TaskDetail> =>
  request<TaskDetail>(`/tasks/${id}/retry`, { method: 'POST' });

export const exportTaskUrl = (id: string): string => `${BASE}/tasks/${id}/export`;

export const deleteTask = (id: string): Promise<void> =>
  request<void>(`/tasks/${id}`, { method: 'DELETE' });

export const getTaskRawOutput = (id: string): Promise<{
  task_id: string;
  match_id: string | null;
  videos: Array<{
    video_id: string;
    sequence: number;
    filename: string;
    raw_output: string | null;
  }>;
}> =>
  request(`/tasks/${id}/raw-output`);

// --- Prompt templates ---
export const listPromptTemplates = (): Promise<PromptTemplateOut[]> =>
  request<PromptTemplateOut[]>('/prompt-templates');

export const createPromptTemplate = (
  body: PromptTemplateCreate,
): Promise<PromptTemplateOut> =>
  request<PromptTemplateOut>('/prompt-templates', {
    method: 'POST',
    body: JSON.stringify(body),
  });

export const updatePromptTemplate = (
  id: string,
  body: PromptTemplateUpdate,
): Promise<PromptTemplateOut> =>
  request<PromptTemplateOut>(`/prompt-templates/${id}`, {
    method: 'PUT',
    body: JSON.stringify(body),
  });

export const deletePromptTemplate = (id: string): Promise<void> =>
  request<void>(`/prompt-templates/${id}`, { method: 'DELETE' });

export const setDefaultPromptTemplate = (
  id: string,
): Promise<PromptTemplateOut> =>
  request<PromptTemplateOut>(`/prompt-templates/${id}/set-default`, {
    method: 'POST',
  });

// --- Health ---
export const checkHealth = (): Promise<{ status: string }> =>
  fetch('/health/live').then((r) => r.json());

// --- Matches (video upload & browse) ---

export const uploadVideos = (
  files: File[],
  onProgress?: (loaded: number, total: number) => void,
): Promise<UploadAcceptedResponse> => {
  return new Promise((resolve, reject) => {
    const formData = new FormData();
    for (const file of files) {
      formData.append('files', file);
    }

    const xhr = new XMLHttpRequest();
    xhr.open('POST', `${BASE}/matches/upload`);

    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable && onProgress) {
        onProgress(e.loaded, e.total);
      }
    };

    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        try {
          resolve(JSON.parse(xhr.responseText) as UploadAcceptedResponse);
        } catch (e) {
          reject(new ApiError('PARSE_ERROR', 'Failed to parse response', xhr.status));
        }
      } else {
        try {
          const err = JSON.parse(xhr.responseText) as ErrorResponse;
          reject(new ApiError(err?.code || 'UNKNOWN', err?.message || xhr.statusText, xhr.status, err?.details));
        } catch {
          reject(new ApiError('UNKNOWN', xhr.statusText, xhr.status));
        }
      }
    };

    xhr.onerror = () => {
      reject(new ApiError('NETWORK_ERROR', 'Network error during upload', 0));
    };

    xhr.send(formData);
  });
};

export const getUploadJob = (uploadId: string): Promise<UploadJob> =>
  request<UploadJob>(`/matches/uploads/${uploadId}`);

export const listMatches = (params: {
  keyword?: string;
  page?: number;
  page_size?: number;
}): Promise<PaginatedResponse<MatchSummary>> => {
  const q = new URLSearchParams();
  if (params.keyword) q.set('keyword', params.keyword);
  q.set('page', String(params.page ?? 1));
  q.set('page_size', String(params.page_size ?? 20));
  return request<PaginatedResponse<MatchSummary>>(`/matches?${q}`);
};

export const getMatch = (id: string): Promise<MatchDetail> =>
  request<MatchDetail>(`/matches/${id}`);

export const deleteMatch = (id: string): Promise<void> =>
  request<void>(`/matches/${id}`, { method: 'DELETE' });

export const analyzeMatch = (
  id: string,
  body: AnalyzeMatchRequest,
  idempotencyKey?: string,
): Promise<TaskSummary[]> =>
  request<TaskSummary[]>(`/matches/${id}/analyze`, {
    method: 'POST',
    body: JSON.stringify(body),
    headers: idempotencyKey ? { 'Idempotency-Key': idempotencyKey } : {},
  });

// --- Config ---
export const getPreprocessingDefaults = (): Promise<{
  mode: 'token_budget' | 'fps';
  max_video_tokens?: number;
  min_frames?: number;
  fps?: number;
}> => request('/config/preprocessing-defaults');

export const getModels = (): Promise<ModelOption[]> =>
  request<ModelOption[]>('/config/models');
