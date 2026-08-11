"use client";

import { useEffect, useState } from "react";

import {
  acceptVideo,
  ApiError,
  getPartners,
  getVideos,
  rejectVideo,
  triggerAiFilter,
} from "@/lib/api-client";
import type { PartnerRead, SourceRead, VideoRead, VideoStatus } from "@/lib/types";
import { EmptyState } from "@/components/EmptyState";
import { ErrorState } from "@/components/ErrorState";
import { LoadingState } from "@/components/LoadingState";
import { StatusBadge } from "@/components/StatusBadge";

const REVIEW_QUEUE_LIMIT = 50;

// Every status video_service.py's _REVIEWABLE_STATUSES accepts, minus the
// two terminal human decisions (accepted/rejected) -- those have already
// left the queue by definition. AI filtering is optional and never
// bypasses review, so plain "downloaded" (never AI filtered) belongs here
// too, alongside every AI outcome.
const REVIEWABLE_STATUSES: VideoStatus[] = [
  "downloaded",
  "ai_approved",
  "ai_rejected",
  "ai_review_required",
  "ai_failed",
];

export default function ReviewPage() {
  const [videos, setVideos] = useState<VideoRead[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [pendingId, setPendingId] = useState<string | null>(null);
  const [actionErrors, setActionErrors] = useState<Record<string, string>>({});
  const [sourcesById, setSourcesById] = useState<Record<string, SourceRead>>({});

  // Used only to show each card's platform badge -- a transient failure
  // here just means the badge doesn't render, not a page-level error.
  useEffect(() => {
    getPartners()
      .then((partners: PartnerRead[]) => {
        const map: Record<string, SourceRead> = {};
        for (const partner of partners) {
          for (const source of partner.sources) map[source.id] = source;
        }
        setSourcesById(map);
      })
      .catch(() => {});
  }, []);

  function load() {
    // `videos` already starts as null (useState above); no need to reset
    // it synchronously here -- see videos/page.tsx for why that's avoided.
    Promise.all(
      REVIEWABLE_STATUSES.map((status) => getVideos({ status, limit: REVIEW_QUEUE_LIMIT })),
    )
      .then((lists) => {
        const merged = lists.flat();
        merged.sort(
          (a, b) => new Date(a.discovered_at).getTime() - new Date(b.discovered_at).getTime(),
        );
        setVideos(merged);
      })
      .catch((err: unknown) => {
        setError(err instanceof ApiError ? err.message : "Failed to load the review queue");
      });
  }

  useEffect(() => {
    load();
  }, []);

  async function handleDecision(videoId: string, decision: "accept" | "reject") {
    setPendingId(videoId);
    setActionErrors((prev) => ({ ...prev, [videoId]: "" }));
    try {
      if (decision === "accept") {
        await acceptVideo(videoId);
      } else {
        await rejectVideo(videoId);
      }
      // The video is now accepted/rejected -- a terminal status, no longer
      // one of REVIEWABLE_STATUSES, so it leaves the queue.
      setVideos((prev) => (prev ? prev.filter((v) => v.id !== videoId) : prev));
    } catch (err) {
      const message = err instanceof ApiError ? err.message : `Failed to ${decision} video`;
      setActionErrors((prev) => ({ ...prev, [videoId]: message }));
    } finally {
      setPendingId(null);
    }
  }

  async function handleFilter(videoId: string) {
    setPendingId(videoId);
    setActionErrors((prev) => ({ ...prev, [videoId]: "" }));
    try {
      const updated = await triggerAiFilter(videoId);
      setVideos((prev) => (prev ? prev.map((v) => (v.id === videoId ? updated : v)) : prev));
    } catch (err) {
      const message = err instanceof ApiError ? err.message : "Failed to trigger AI filter";
      setActionErrors((prev) => ({ ...prev, [videoId]: message }));
    } finally {
      setPendingId(null);
    }
  }

  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-xl font-semibold tracking-tight text-black dark:text-zinc-50">
          Review Queue
        </h1>
        <p className="mt-1 text-sm text-zinc-600 dark:text-zinc-400">
          Downloaded videos awaiting an accept/reject decision. AI filtering is optional
          context, never a substitute for the decision below.
        </p>
      </div>

      {error && <ErrorState message={error} />}
      {!error && videos === null && <LoadingState />}
      {!error && videos !== null && videos.length === 0 && (
        <EmptyState message="Nothing to review right now." />
      )}

      {!error && videos !== null && videos.length > 0 && (
        <ul className="flex flex-col gap-3">
          {videos.map((video) => (
            <li
              key={video.id}
              className="flex flex-col gap-3 rounded-lg border border-zinc-200 px-4 py-3 dark:border-zinc-800"
            >
              <div className="flex items-center justify-between gap-4">
                <div className="flex flex-col gap-0.5 overflow-hidden">
                  <div className="flex items-center gap-2">
                    {sourcesById[video.source_id] && (
                      <span className="rounded-full bg-zinc-100 px-2 py-0.5 text-[10px] font-medium capitalize text-zinc-700 dark:bg-zinc-800 dark:text-zinc-300">
                        {sourcesById[video.source_id].platform}
                      </span>
                    )}
                    <span className="truncate text-sm font-medium text-black dark:text-zinc-50">
                      {video.caption || video.external_id}
                    </span>
                  </div>
                  <span className="text-xs text-zinc-500 dark:text-zinc-400">
                    Discovered {new Date(video.discovered_at).toLocaleString()}
                  </span>
                </div>
                <a
                  href={`/videos/${video.id}`}
                  className="shrink-0 text-xs text-zinc-500 underline dark:text-zinc-400"
                >
                  View detail
                </a>
              </div>

              {video.latest_ai_evaluation ? (
                <div className="flex flex-col gap-1 rounded-md bg-zinc-50 px-3 py-2 dark:bg-zinc-900">
                  <div className="flex items-center gap-2">
                    <span className="text-xs text-zinc-500 dark:text-zinc-400">AI:</span>
                    <StatusBadge status={video.latest_ai_evaluation.decision} />
                    {video.latest_ai_evaluation.confidence != null && (
                      <span className="text-xs text-zinc-500 dark:text-zinc-400">
                        {(video.latest_ai_evaluation.confidence * 100).toFixed(0)}% confidence
                      </span>
                    )}
                  </div>
                  {video.latest_ai_evaluation.reasoning && (
                    <p className="text-xs text-zinc-600 dark:text-zinc-400">
                      {video.latest_ai_evaluation.reasoning}
                    </p>
                  )}
                </div>
              ) : (
                <button
                  type="button"
                  onClick={() => handleFilter(video.id)}
                  disabled={pendingId === video.id}
                  className="self-start rounded-md border border-purple-600 px-3 py-1 text-xs font-medium text-purple-700 transition-colors hover:bg-purple-50 disabled:cursor-not-allowed disabled:opacity-50 dark:text-purple-400 dark:hover:bg-purple-950"
                >
                  Run AI Filter
                </button>
              )}

              <div className="flex items-center gap-3">
                <button
                  type="button"
                  onClick={() => handleDecision(video.id, "accept")}
                  disabled={pendingId === video.id}
                  className="rounded-md border border-green-600 px-4 py-1.5 text-sm font-medium text-green-700 transition-colors hover:bg-green-50 disabled:cursor-not-allowed disabled:opacity-50 dark:text-green-400 dark:hover:bg-green-950"
                >
                  Accept
                </button>
                <button
                  type="button"
                  onClick={() => handleDecision(video.id, "reject")}
                  disabled={pendingId === video.id}
                  className="rounded-md border border-red-600 px-4 py-1.5 text-sm font-medium text-red-700 transition-colors hover:bg-red-50 disabled:cursor-not-allowed disabled:opacity-50 dark:text-red-400 dark:hover:bg-red-950"
                >
                  Reject
                </button>
              </div>

              {actionErrors[video.id] && <ErrorState message={actionErrors[video.id]} />}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
