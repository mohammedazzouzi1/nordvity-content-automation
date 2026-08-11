"use client";

import { use, useCallback, useEffect, useState } from "react";

import { ApiError, getIngestionJobs, getSource, triggerIngestion } from "@/lib/api-client";
import type { IngestionJobRead, SourceRead } from "@/lib/types";
import { EmptyState } from "@/components/EmptyState";
import { ErrorState } from "@/components/ErrorState";
import { LoadingState } from "@/components/LoadingState";
import { StatusBadge } from "@/components/StatusBadge";
import { usePolling } from "@/lib/use-polling";

function isJobListTerminal(jobs: IngestionJobRead[]): boolean {
  const latest = jobs[0];
  return !latest || latest.status === "completed" || latest.status === "failed";
}

export default function SourceDetailPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);

  const [source, setSource] = useState<SourceRead | null>(null);
  const [sourceError, setSourceError] = useState<string | null>(null);
  const [triggering, setTriggering] = useState(false);
  const [triggerError, setTriggerError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    getSource(id)
      .then((data) => {
        if (!cancelled) setSource(data);
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setSourceError(err instanceof ApiError ? err.message : "Failed to load source");
        }
      });
    return () => {
      cancelled = true;
    };
  }, [id]);

  const fetchJobs = useCallback(() => getIngestionJobs(id), [id]);
  const jobs = usePolling(fetchJobs, isJobListTerminal, { intervalMs: 3000 });

  async function handleTriggerIngestion() {
    setTriggering(true);
    setTriggerError(null);
    try {
      await triggerIngestion(id);
      jobs.restart();
    } catch (err) {
      setTriggerError(err instanceof ApiError ? err.message : "Failed to trigger ingestion");
    } finally {
      setTriggering(false);
    }
  }

  return (
    <div className="flex flex-col gap-6">
      {sourceError && <ErrorState message={sourceError} />}

      {!sourceError && source === null && <LoadingState />}

      {source && (
        <>
          <div>
            <h1 className="text-xl font-semibold tracking-tight text-black dark:text-zinc-50">
              {source.profile_url}
            </h1>
            <div className="mt-2 flex flex-wrap items-center gap-2">
              <StatusBadge status={source.platform} />
              <StatusBadge status={source.is_active ? "active" : "inactive"} />
              {source.external_id && (
                <span className="text-sm text-zinc-500 dark:text-zinc-400">
                  {source.external_id}
                </span>
              )}
            </div>
          </div>

          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={handleTriggerIngestion}
              disabled={triggering || !source.is_active}
              className="rounded-md bg-black px-4 py-2 text-sm font-medium text-white transition-colors hover:bg-zinc-800 disabled:cursor-not-allowed disabled:opacity-50 dark:bg-white dark:text-black dark:hover:bg-zinc-200"
            >
              {triggering ? "Triggering..." : "Trigger Ingestion"}
            </button>
            {!source.is_active && (
              <span className="text-xs text-zinc-500 dark:text-zinc-400">
                Source is inactive -- ingestion cannot be triggered.
              </span>
            )}
          </div>
          {triggerError && <ErrorState message={triggerError} />}

          <section className="flex flex-col gap-3">
            <h2 className="font-medium text-black dark:text-zinc-50">Ingestion Jobs</h2>

            {jobs.error && <ErrorState message={jobs.error} />}
            {!jobs.error && jobs.loading && <LoadingState />}
            {!jobs.error && !jobs.loading && jobs.data && jobs.data.length === 0 && (
              <EmptyState message="No ingestion jobs yet -- trigger one above." />
            )}

            {jobs.data && jobs.data.length > 0 && (
              <ul className="flex flex-col gap-2">
                {jobs.data.map((job) => (
                  <li
                    key={job.id}
                    className="flex flex-col gap-2 rounded-lg border border-zinc-200 px-4 py-3 dark:border-zinc-800"
                  >
                    <div className="flex items-center justify-between gap-4">
                      <StatusBadge status={job.status} />
                      <span className="text-xs text-zinc-500 dark:text-zinc-400">
                        {new Date(job.created_at).toLocaleString()}
                      </span>
                    </div>
                    {job.status === "completed" && (
                      <p className="text-sm text-zinc-600 dark:text-zinc-400">
                        Discovered {job.discovered_count ?? 0}, created {job.created_count ?? 0},
                        duplicates {job.duplicate_count ?? 0}, failed {job.failed_count ?? 0}.
                      </p>
                    )}
                    {job.status === "failed" && job.error_message && (
                      <ErrorState message={job.error_message} />
                    )}
                  </li>
                ))}
              </ul>
            )}
          </section>
        </>
      )}
    </div>
  );
}
