"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { ApiError, getPartners, getVideos } from "@/lib/api-client";
import type { PartnerRead, SourceRead, VideoRead, VideoStatus } from "@/lib/types";
import { EmptyState } from "@/components/EmptyState";
import { ErrorState } from "@/components/ErrorState";
import { LoadingState } from "@/components/LoadingState";
import { StatusBadge } from "@/components/StatusBadge";

const STATUS_OPTIONS: VideoStatus[] = [
  "discovered",
  "queued",
  "downloading",
  "downloaded",
  "ai_approved",
  "ai_rejected",
  "ai_review_required",
  "ai_failed",
  "accepted",
  "rejected",
  "processing",
  "processed",
  "failed",
];

const PAGE_SIZE = 20;

export default function VideosPage() {
  const [sources, setSources] = useState<SourceRead[]>([]);
  const [statusFilter, setStatusFilter] = useState<VideoStatus | "">("");
  const [sourceFilter, setSourceFilter] = useState<string>("");
  const [offset, setOffset] = useState(0);

  const [videos, setVideos] = useState<VideoRead[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Sources list is only used to populate the filter dropdown -- the
  // existing GET /api/v1/partners response already embeds every source.
  useEffect(() => {
    getPartners()
      .then((partners: PartnerRead[]) => setSources(partners.flatMap((p) => p.sources)))
      .catch(() => {
        // Filter dropdown degrades to "all sources" if this fails; the
        // main video list load below will surface any real error.
      });
  }, []);

  useEffect(() => {
    let cancelled = false;
    // Deliberately doesn't reset `videos` to null before refetching: the
    // previous list stays visible (no loading flash) until replaced by
    // the .then() callback below -- setState must not be called
    // synchronously in an effect body per this project's lint rules.
    getVideos({
      status: statusFilter || undefined,
      sourceId: sourceFilter || undefined,
      limit: PAGE_SIZE,
      offset,
    })
      .then((data) => {
        if (!cancelled) setVideos(data);
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setError(err instanceof ApiError ? err.message : "Failed to load videos");
        }
      });
    return () => {
      cancelled = true;
    };
  }, [statusFilter, sourceFilter, offset]);

  return (
    <div className="flex flex-col gap-6">
      <h1 className="text-xl font-semibold tracking-tight text-black dark:text-zinc-50">
        Videos
      </h1>

      <div className="flex flex-wrap gap-3">
        <select
          value={statusFilter}
          onChange={(e) => {
            setStatusFilter(e.target.value as VideoStatus | "");
            setOffset(0);
          }}
          className="rounded-md border border-zinc-300 bg-transparent px-3 py-1.5 text-sm dark:border-zinc-700"
        >
          <option value="">All statuses</option>
          {STATUS_OPTIONS.map((s) => (
            <option key={s} value={s}>
              {s}
            </option>
          ))}
        </select>

        <select
          value={sourceFilter}
          onChange={(e) => {
            setSourceFilter(e.target.value);
            setOffset(0);
          }}
          className="rounded-md border border-zinc-300 bg-transparent px-3 py-1.5 text-sm dark:border-zinc-700"
        >
          <option value="">All sources</option>
          {sources.map((s) => (
            <option key={s.id} value={s.id}>
              {s.profile_url}
            </option>
          ))}
        </select>
      </div>

      {error && <ErrorState message={error} />}
      {!error && videos === null && <LoadingState />}
      {!error && videos !== null && videos.length === 0 && (
        <EmptyState message="No videos match the current filters." />
      )}

      {!error && videos !== null && videos.length > 0 && (
        <ul className="flex flex-col gap-2">
          {videos.map((video) => (
            <li key={video.id}>
              <Link
                href={`/videos/${video.id}`}
                className="flex items-center justify-between gap-4 rounded-lg border border-zinc-200 px-4 py-3 transition-colors hover:border-zinc-400 dark:border-zinc-800 dark:hover:border-zinc-600"
              >
                <div className="flex flex-col gap-0.5 overflow-hidden">
                  <span className="truncate text-sm font-medium text-black dark:text-zinc-50">
                    {video.caption || video.external_id}
                  </span>
                  <span className="text-xs text-zinc-500 dark:text-zinc-400">
                    Discovered {new Date(video.discovered_at).toLocaleString()}
                  </span>
                </div>
                <StatusBadge status={video.status} />
              </Link>
            </li>
          ))}
        </ul>
      )}

      <div className="flex items-center justify-between">
        <button
          type="button"
          onClick={() => setOffset((o) => Math.max(0, o - PAGE_SIZE))}
          disabled={offset === 0}
          className="rounded-md border border-zinc-300 px-3 py-1.5 text-sm disabled:cursor-not-allowed disabled:opacity-50 dark:border-zinc-700"
        >
          Previous
        </button>
        <button
          type="button"
          onClick={() => setOffset((o) => o + PAGE_SIZE)}
          disabled={!videos || videos.length < PAGE_SIZE}
          className="rounded-md border border-zinc-300 px-3 py-1.5 text-sm disabled:cursor-not-allowed disabled:opacity-50 dark:border-zinc-700"
        >
          Next
        </button>
      </div>
    </div>
  );
}
