/**
 * TypeScript mirrors of the backend's Pydantic response schemas
 * (backend/app/schemas/*.py) and the enums they reference
 * (backend/app/models/enums.py). Kept in lockstep with those files by
 * hand -- there is no shared schema generation in this repo.
 */

export type Platform = "instagram" | "tiktok" | "facebook";

export type VideoStatus =
  | "discovered"
  | "queued"
  | "downloading"
  | "downloaded"
  | "ai_approved"
  | "ai_rejected"
  | "ai_review_required"
  | "ai_failed"
  | "accepted"
  | "rejected"
  | "processing"
  | "processed"
  | "failed";

export type ProcessingJobStatus = "pending" | "running" | "completed" | "failed";

export type ProcessingJobType = "download" | "filter" | "transform";

export type AIDecision = "approved" | "rejected" | "review_required" | "failed";

export interface SourceRead {
  id: string;
  partner_id: string;
  platform: Platform;
  profile_url: string;
  external_id: string | null;
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

export interface PartnerRead {
  id: string;
  name: string;
  description: string | null;
  is_active: boolean;
  created_at: string;
  updated_at: string;
  sources: SourceRead[];
}

export interface AIEvaluationRead {
  id: string;
  video_id: string;
  decision: AIDecision;
  confidence: number | null;
  relevance_score: number | null;
  quality_score: number | null;
  brand_suitability_score: number | null;
  content_suitability_score: number | null;
  reasoning: string | null;
  provider: string;
  model: string;
  created_at: string;
  updated_at: string;
}

export interface VideoRead {
  id: string;
  source_id: string;
  external_id: string;
  source_url: string;
  caption: string | null;
  status: VideoStatus;
  published_at: string | null;
  discovered_at: string;
  local_path: string | null;
  checksum: string | null;
  duration_seconds: number | null;
  file_size_bytes: number | null;
  transformed_path: string | null;
  transformed_checksum: string | null;
  transformed_file_size_bytes: number | null;
  created_at: string;
  updated_at: string;
  latest_ai_evaluation: AIEvaluationRead | null;
}

export interface IngestionJobRead {
  id: string;
  source_id: string;
  status: ProcessingJobStatus;
  error_message: string | null;
  started_at: string | null;
  completed_at: string | null;
  discovered_count: number | null;
  created_count: number | null;
  duplicate_count: number | null;
  failed_count: number | null;
  created_at: string;
  updated_at: string;
}

export interface ProcessingJobRead {
  id: string;
  video_id: string;
  job_type: ProcessingJobType;
  status: ProcessingJobStatus;
  error_message: string | null;
  started_at: string | null;
  completed_at: string | null;
  created_at: string;
  updated_at: string;
}
