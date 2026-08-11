/**
 * Browser-side API client. Every function here calls the same-origin
 * /api/... Route Handlers (src/app/api/**), never the FastAPI backend
 * directly -- see backend-proxy.ts for why.
 */
import type {
  AIEvaluationRead,
  IngestionJobRead,
  PartnerRead,
  ProcessingJobRead,
  SourceRead,
  VideoRead,
  VideoStatus,
} from "./types";

export class ApiError extends Error {
  status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

async function extractErrorDetail(res: Response): Promise<string> {
  try {
    const body = await res.json();
    if (body && typeof body.detail === "string") return body.detail;
    if (body && body.detail) return JSON.stringify(body.detail);
  } catch {
    // response wasn't JSON -- fall through to the status text below
  }
  return res.statusText || `Request failed with status ${res.status}`;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`/api${path}`, {
    ...init,
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
  });
  if (!res.ok) {
    throw new ApiError(res.status, await extractErrorDetail(res));
  }
  if (res.status === 204) {
    return undefined as T;
  }
  return (await res.json()) as T;
}

export function getPartners(): Promise<PartnerRead[]> {
  return request<PartnerRead[]>("/partners");
}

export function getSource(id: string): Promise<SourceRead> {
  return request<SourceRead>(`/sources/${id}`);
}

export function triggerIngestion(sourceId: string): Promise<IngestionJobRead> {
  return request<IngestionJobRead>(`/sources/${sourceId}/ingest`, { method: "POST" });
}

export function getIngestionJobs(sourceId: string): Promise<IngestionJobRead[]> {
  return request<IngestionJobRead[]>(`/sources/${sourceId}/ingestion-jobs`);
}

export interface VideoListFilters {
  status?: VideoStatus;
  sourceId?: string;
  limit?: number;
  offset?: number;
}

export function getVideos(filters: VideoListFilters = {}): Promise<VideoRead[]> {
  const params = new URLSearchParams();
  if (filters.status) params.set("status", filters.status);
  if (filters.sourceId) params.set("source_id", filters.sourceId);
  if (filters.limit != null) params.set("limit", String(filters.limit));
  if (filters.offset != null) params.set("offset", String(filters.offset));
  const qs = params.toString();
  return request<VideoRead[]>(`/videos${qs ? `?${qs}` : ""}`);
}

export function getVideo(id: string): Promise<VideoRead> {
  return request<VideoRead>(`/videos/${id}`);
}

export function getVideoJobs(id: string): Promise<ProcessingJobRead[]> {
  return request<ProcessingJobRead[]>(`/videos/${id}/jobs`);
}

/** URL for the <video> preview player -- not fetched via `request()`
 * (binary, not JSON); the element's own `src` hits this same-origin
 * proxy route directly. */
export function getVideoFileUrl(id: string): string {
  return `/api/videos/${id}/file`;
}

// Always 202 -- see backend/app/api/videos.py::filter_video's comment.
export function triggerAiFilter(id: string): Promise<VideoRead> {
  return request<VideoRead>(`/videos/${id}/filter`, { method: "POST" });
}

export function getAiEvaluations(id: string): Promise<AIEvaluationRead[]> {
  return request<AIEvaluationRead[]>(`/videos/${id}/ai-evaluations`);
}

// Always 202 -- see backend/app/api/videos.py::transform_video_endpoint's comment.
export function triggerTransform(id: string): Promise<VideoRead> {
  return request<VideoRead>(`/videos/${id}/transform`, { method: "POST" });
}

/** URL for the transformed-output preview player -- same reasoning as
 * getVideoFileUrl above (binary, not JSON; fetched directly by a <video>
 * element's `src`). */
export function getVideoTransformedFileUrl(id: string): string {
  return `/api/videos/${id}/transformed-file`;
}

export function acceptVideo(id: string): Promise<VideoRead> {
  return request<VideoRead>(`/videos/${id}/accept`, { method: "POST" });
}

export function rejectVideo(id: string): Promise<VideoRead> {
  return request<VideoRead>(`/videos/${id}/reject`, { method: "POST" });
}

export interface DownloadResult {
  /** 200 = file already existed, no-op. 202 = freshly queued or already in flight. */
  status: 200 | 202;
  video: VideoRead;
}

export async function triggerDownload(id: string): Promise<DownloadResult> {
  const res = await fetch(`/api/videos/${id}/download`, { method: "POST" });
  if (!res.ok) {
    throw new ApiError(res.status, await extractErrorDetail(res));
  }
  const video = (await res.json()) as VideoRead;
  return { status: res.status as 200 | 202, video };
}
