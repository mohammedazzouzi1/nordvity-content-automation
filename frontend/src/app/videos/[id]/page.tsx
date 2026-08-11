"use client";

import { use, useCallback, useEffect, useState } from "react";

import {
  acceptVideo,
  ApiError,
  getAiEvaluations,
  getSource,
  getVideo,
  getVideoFileUrl,
  getVideoJobs,
  getVideoTransformedFileUrl,
  rejectVideo,
  triggerAiFilter,
  triggerDownload,
  triggerTransform,
} from "@/lib/api-client";
import type { AIEvaluationRead, ProcessingJobRead, SourceRead, VideoRead } from "@/lib/types";
import { EmptyState } from "@/components/EmptyState";
import { ErrorState } from "@/components/ErrorState";
import { LoadingState } from "@/components/LoadingState";
import { StatusBadge } from "@/components/StatusBadge";
import { usePolling } from "@/lib/use-polling";

function isJobListTerminal(jobs: ProcessingJobRead[]): boolean {
  const latest = jobs[0];
  return !latest || latest.status === "completed" || latest.status === "failed";
}

function formatScore(score: number | null): string {
  return score != null ? `${(score * 100).toFixed(0)}%` : "-";
}

export default function VideoDetailPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);

  const [video, setVideo] = useState<VideoRead | null>(null);
  const [videoError, setVideoError] = useState<string | null>(null);
  const [source, setSource] = useState<SourceRead | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [actionPending, setActionPending] = useState<
    "accept" | "reject" | "download" | "filter" | "transform" | null
  >(null);
  const [lastDownloadStatus, setLastDownloadStatus] = useState<200 | 202 | null>(null);

  const loadVideo = useCallback(() => {
    return getVideo(id)
      .then((data) => setVideo(data))
      .catch((err: unknown) => {
        setVideoError(err instanceof ApiError ? err.message : "Failed to load video");
      });
  }, [id]);

  useEffect(() => {
    loadVideo();
  }, [loadVideo]);

  // Fetched once the video itself has loaded (need its source_id) --
  // failure here degrades gracefully (platform/source panel just doesn't
  // render) rather than blocking the rest of the page.
  useEffect(() => {
    if (!video) return;
    getSource(video.source_id)
      .then(setSource)
      .catch(() => {});
  }, [video?.source_id]); // eslint-disable-line react-hooks/exhaustive-deps

  const fetchJobs = useCallback(() => getVideoJobs(id), [id]);
  const jobs = usePolling(fetchJobs, isJobListTerminal, { intervalMs: 3000 });

  // The video itself (status, local_path/transformed_path, etc.) only
  // ever changes as a side effect of a background job -- download,
  // filter, and transform all run on the Celery worker, not in the
  // request that enqueues them. Re-fetching on every jobs poll tick
  // (piggybacking on its cadence, same as the AI evaluations effect
  // below) is what picks up "download/filter/transform just completed"
  // without a second interval of its own.
  useEffect(() => {
    if (!jobs.data) return;
    loadVideo();
  }, [jobs.data, loadVideo]);

  // AI evaluations only ever get a new row once the FILTER job that
  // produced it reaches a terminal state -- piggybacking on the jobs poll's
  // cadence (refetching whenever it ticks) is simpler than a second
  // interval, and naturally stops once jobs polling does.
  const [evaluations, setEvaluations] = useState<AIEvaluationRead[] | null>(null);
  useEffect(() => {
    if (!jobs.data) return;
    getAiEvaluations(id)
      .then(setEvaluations)
      .catch(() => {
        // Non-critical: the review queue/detail's `latest_ai_evaluation`
        // field is the primary source of truth; this list is supplementary
        // history, so a transient failure here doesn't need its own
        // ErrorState.
      });
  }, [id, jobs.data]);

  async function handleAccept() {
    setActionPending("accept");
    setActionError(null);
    try {
      const updated = await acceptVideo(id);
      setVideo(updated);
    } catch (err) {
      setActionError(err instanceof ApiError ? err.message : "Failed to accept video");
    } finally {
      setActionPending(null);
    }
  }

  async function handleReject() {
    setActionPending("reject");
    setActionError(null);
    try {
      const updated = await rejectVideo(id);
      setVideo(updated);
    } catch (err) {
      setActionError(err instanceof ApiError ? err.message : "Failed to reject video");
    } finally {
      setActionPending(null);
    }
  }

  async function handleDownload() {
    setActionPending("download");
    setActionError(null);
    try {
      const result = await triggerDownload(id);
      setVideo(result.video);
      setLastDownloadStatus(result.status);
      jobs.restart();
    } catch (err) {
      setActionError(err instanceof ApiError ? err.message : "Failed to trigger download");
    } finally {
      setActionPending(null);
    }
  }

  async function handleFilter() {
    setActionPending("filter");
    setActionError(null);
    try {
      const updated = await triggerAiFilter(id);
      setVideo(updated);
      jobs.restart();
    } catch (err) {
      setActionError(err instanceof ApiError ? err.message : "Failed to trigger AI filter");
    } finally {
      setActionPending(null);
    }
  }

  async function handleTransform() {
    setActionPending("transform");
    setActionError(null);
    try {
      const updated = await triggerTransform(id);
      setVideo(updated);
      jobs.restart();
    } catch (err) {
      setActionError(err instanceof ApiError ? err.message : "Failed to trigger transform");
    } finally {
      setActionPending(null);
    }
  }

  return (
    <div className="flex flex-col gap-6">
      {videoError && <ErrorState message={videoError} />}
      {!videoError && video === null && <LoadingState />}

      {video && (
        <>
          <div>
            <h1 className="text-xl font-semibold tracking-tight text-black dark:text-zinc-50">
              {video.caption || video.external_id}
            </h1>
            <div className="mt-2 flex flex-wrap items-center gap-2">
              <StatusBadge status={video.status} />
              {source && (
                <span className="rounded-full bg-zinc-100 px-2.5 py-0.5 text-xs font-medium capitalize text-zinc-700 dark:bg-zinc-800 dark:text-zinc-300">
                  {source.platform}
                </span>
              )}
              <span className="text-xs text-zinc-500 dark:text-zinc-400">
                Discovered {new Date(video.discovered_at).toLocaleString()}
              </span>
            </div>
          </div>

          {video.local_path && (
            <video
              key={video.id}
              controls
              preload="metadata"
              className="max-h-[480px] w-full rounded-lg bg-black"
            >
              <source src={getVideoFileUrl(video.id)} />
              Your browser does not support video playback.
            </video>
          )}

          {video.transformed_path && (
            <section className="flex flex-col gap-2">
              <h2 className="font-medium text-black dark:text-zinc-50">Transformed Output</h2>
              <video
                key={`${video.id}-transformed`}
                controls
                preload="metadata"
                className="max-h-[480px] w-full rounded-lg bg-black"
              >
                <source src={getVideoTransformedFileUrl(video.id)} />
                Your browser does not support video playback.
              </video>
              <dl className="grid grid-cols-2 gap-x-6 gap-y-2 text-sm sm:grid-cols-3">
                <div>
                  <dt className="text-zinc-500 dark:text-zinc-400">Checksum</dt>
                  <dd className="truncate text-black dark:text-zinc-50">
                    {video.transformed_checksum ?? "-"}
                  </dd>
                </div>
                <div>
                  <dt className="text-zinc-500 dark:text-zinc-400">File size</dt>
                  <dd className="text-black dark:text-zinc-50">
                    {video.transformed_file_size_bytes != null
                      ? `${(video.transformed_file_size_bytes / 1024 / 1024).toFixed(2)} MB`
                      : "-"}
                  </dd>
                </div>
              </dl>
            </section>
          )}

          <dl className="grid grid-cols-2 gap-x-6 gap-y-2 text-sm sm:grid-cols-3">
            <div>
              <dt className="text-zinc-500 dark:text-zinc-400">Source</dt>
              <dd className="truncate text-black dark:text-zinc-50">
                {source ? (
                  <a
                    href={`/sources/${source.id}`}
                    className="underline"
                  >
                    {source.profile_url}
                  </a>
                ) : (
                  "-"
                )}
              </dd>
            </div>
            <div>
              <dt className="text-zinc-500 dark:text-zinc-400">Source URL (this post)</dt>
              <dd className="truncate text-black dark:text-zinc-50">
                <a href={video.source_url} target="_blank" rel="noreferrer" className="underline">
                  {video.source_url}
                </a>
              </dd>
            </div>
            <div>
              <dt className="text-zinc-500 dark:text-zinc-400">Checksum</dt>
              <dd className="truncate text-black dark:text-zinc-50">
                {video.checksum ?? "-"}
              </dd>
            </div>
            <div>
              <dt className="text-zinc-500 dark:text-zinc-400">File size</dt>
              <dd className="text-black dark:text-zinc-50">
                {video.file_size_bytes != null
                  ? `${(video.file_size_bytes / 1024 / 1024).toFixed(2)} MB`
                  : "-"}
              </dd>
            </div>
          </dl>

          <div className="flex flex-wrap items-center gap-3">
            <button
              type="button"
              onClick={handleDownload}
              disabled={actionPending !== null}
              className="rounded-md bg-black px-4 py-2 text-sm font-medium text-white transition-colors hover:bg-zinc-800 disabled:cursor-not-allowed disabled:opacity-50 dark:bg-white dark:text-black dark:hover:bg-zinc-200"
            >
              {actionPending === "download" ? "Triggering..." : "Trigger Download"}
            </button>
            <button
              type="button"
              onClick={handleFilter}
              disabled={actionPending !== null}
              className="rounded-md border border-purple-600 px-4 py-2 text-sm font-medium text-purple-700 transition-colors hover:bg-purple-50 disabled:cursor-not-allowed disabled:opacity-50 dark:text-purple-400 dark:hover:bg-purple-950"
            >
              {actionPending === "filter" ? "Triggering..." : "Run AI Filter"}
            </button>
            <button
              type="button"
              onClick={handleAccept}
              disabled={actionPending !== null}
              className="rounded-md border border-green-600 px-4 py-2 text-sm font-medium text-green-700 transition-colors hover:bg-green-50 disabled:cursor-not-allowed disabled:opacity-50 dark:text-green-400 dark:hover:bg-green-950"
            >
              {actionPending === "accept" ? "Accepting..." : "Accept"}
            </button>
            <button
              type="button"
              onClick={handleReject}
              disabled={actionPending !== null}
              className="rounded-md border border-red-600 px-4 py-2 text-sm font-medium text-red-700 transition-colors hover:bg-red-50 disabled:cursor-not-allowed disabled:opacity-50 dark:text-red-400 dark:hover:bg-red-950"
            >
              {actionPending === "reject" ? "Rejecting..." : "Reject"}
            </button>
            <button
              type="button"
              onClick={handleTransform}
              disabled={actionPending !== null}
              className="rounded-md border border-indigo-600 px-4 py-2 text-sm font-medium text-indigo-700 transition-colors hover:bg-indigo-50 disabled:cursor-not-allowed disabled:opacity-50 dark:text-indigo-400 dark:hover:bg-indigo-950"
            >
              {actionPending === "transform" ? "Triggering..." : "Transform"}
            </button>
          </div>

          {lastDownloadStatus === 200 && (
            <p className="text-sm text-zinc-600 dark:text-zinc-400">
              File already existed on disk -- nothing was queued.
            </p>
          )}
          {lastDownloadStatus === 202 && (
            <p className="text-sm text-zinc-600 dark:text-zinc-400">
              Download queued -- see job status below.
            </p>
          )}
          {actionError && <ErrorState message={actionError} />}

          {video.latest_ai_evaluation && (
            <section className="flex flex-col gap-2 rounded-lg border border-zinc-200 px-4 py-3 dark:border-zinc-800">
              <div className="flex items-center gap-2">
                <h2 className="font-medium text-black dark:text-zinc-50">Latest AI Evaluation</h2>
                <StatusBadge status={video.latest_ai_evaluation.decision} />
                {video.latest_ai_evaluation.confidence != null && (
                  <span className="text-xs text-zinc-500 dark:text-zinc-400">
                    confidence {(video.latest_ai_evaluation.confidence * 100).toFixed(0)}%
                  </span>
                )}
              </div>
              {video.latest_ai_evaluation.reasoning && (
                <p className="text-sm text-zinc-600 dark:text-zinc-400">
                  {video.latest_ai_evaluation.reasoning}
                </p>
              )}
              <dl className="grid grid-cols-2 gap-x-6 gap-y-1 text-xs sm:grid-cols-4">
                <div>
                  <dt className="text-zinc-500 dark:text-zinc-400">Relevance</dt>
                  <dd className="text-black dark:text-zinc-50">
                    {formatScore(video.latest_ai_evaluation.relevance_score)}
                  </dd>
                </div>
                <div>
                  <dt className="text-zinc-500 dark:text-zinc-400">Quality</dt>
                  <dd className="text-black dark:text-zinc-50">
                    {formatScore(video.latest_ai_evaluation.quality_score)}
                  </dd>
                </div>
                <div>
                  <dt className="text-zinc-500 dark:text-zinc-400">Brand fit</dt>
                  <dd className="text-black dark:text-zinc-50">
                    {formatScore(video.latest_ai_evaluation.brand_suitability_score)}
                  </dd>
                </div>
                <div>
                  <dt className="text-zinc-500 dark:text-zinc-400">Content safety</dt>
                  <dd className="text-black dark:text-zinc-50">
                    {formatScore(video.latest_ai_evaluation.content_suitability_score)}
                  </dd>
                </div>
              </dl>
            </section>
          )}

          <section className="flex flex-col gap-3">
            <h2 className="font-medium text-black dark:text-zinc-50">Jobs</h2>

            {jobs.error && <ErrorState message={jobs.error} />}
            {!jobs.error && jobs.loading && <LoadingState />}
            {!jobs.error && !jobs.loading && jobs.data && jobs.data.length === 0 && (
              <EmptyState message="No jobs yet -- trigger a download, AI filter, or transform above." />
            )}

            {jobs.data && jobs.data.length > 0 && (
              <ul className="flex flex-col gap-2">
                {jobs.data.map((job) => (
                  <li
                    key={job.id}
                    className="flex flex-col gap-2 rounded-lg border border-zinc-200 px-4 py-3 dark:border-zinc-800"
                  >
                    <div className="flex items-center justify-between gap-4">
                      <div className="flex items-center gap-2">
                        <span className="text-xs uppercase text-zinc-500 dark:text-zinc-400">
                          {job.job_type}
                        </span>
                        <StatusBadge status={job.status} />
                      </div>
                      <span className="text-xs text-zinc-500 dark:text-zinc-400">
                        {new Date(job.created_at).toLocaleString()}
                      </span>
                    </div>
                    {job.status === "failed" && job.error_message && (
                      <ErrorState message={job.error_message} />
                    )}
                  </li>
                ))}
              </ul>
            )}
          </section>

          {evaluations && evaluations.length > 0 && (
            <section className="flex flex-col gap-3">
              <h2 className="font-medium text-black dark:text-zinc-50">AI Evaluation History</h2>
              <ul className="flex flex-col gap-2">
                {evaluations.map((evaluation) => (
                  <li
                    key={evaluation.id}
                    className="flex flex-col gap-1 rounded-lg border border-zinc-200 px-4 py-3 dark:border-zinc-800"
                  >
                    <div className="flex items-center justify-between gap-4">
                      <div className="flex items-center gap-2">
                        <StatusBadge status={evaluation.decision} />
                        <span className="text-xs text-zinc-500 dark:text-zinc-400">
                          {evaluation.provider} / {evaluation.model}
                        </span>
                      </div>
                      <span className="text-xs text-zinc-500 dark:text-zinc-400">
                        {new Date(evaluation.created_at).toLocaleString()}
                      </span>
                    </div>
                    {evaluation.reasoning && (
                      <p className="text-sm text-zinc-600 dark:text-zinc-400">
                        {evaluation.reasoning}
                      </p>
                    )}
                  </li>
                ))}
              </ul>
            </section>
          )}
        </>
      )}
    </div>
  );
}
