"use client";

/**
 * Minimal polling hook: calls fetchFn immediately, then again every
 * intervalMs, until isTerminal(data) is true -- then stops. Plain
 * useEffect/setInterval, no data-fetching library, per M10's dependency
 * rule. Used for the two job-status views (ingestion jobs, video jobs)
 * where a PENDING/RUNNING job should keep refreshing until it reaches a
 * terminal state.
 */
import { useCallback, useEffect, useRef, useState } from "react";

interface UsePollingOptions {
  intervalMs?: number;
}

interface UsePollingResult<T> {
  data: T | null;
  error: string | null;
  loading: boolean;
  refetch: () => void;
  /** Re-arms the interval after it stopped on a terminal state -- call
   * this after an action that creates a new, non-terminal job (e.g.
   * triggering a fresh ingestion/download run). */
  restart: () => void;
}

export function usePolling<T>(
  fetchFn: () => Promise<T>,
  isTerminal: (data: T) => boolean,
  options: UsePollingOptions = {},
): UsePollingResult<T> {
  const { intervalMs = 3000 } = options;
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [generation, setGeneration] = useState(0);

  // Always call the latest fetchFn without re-triggering the effect below
  // (fetchFn is typically a fresh closure on every render). Assigned in an
  // effect, not during render, per this project's react-hooks/refs rule.
  const fetchFnRef = useRef(fetchFn);
  useEffect(() => {
    fetchFnRef.current = fetchFn;
  });

  const load = useCallback(async (): Promise<T | null> => {
    try {
      const result = await fetchFnRef.current();
      setData(result);
      setError(null);
      return result;
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load");
      return null;
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    let cancelled = false;
    let timer: ReturnType<typeof setInterval> | undefined;

    const tick = async () => {
      const result = await load();
      if (cancelled) return;
      if (result !== null && isTerminal(result) && timer) {
        clearInterval(timer);
        timer = undefined;
      }
    };

    tick();
    timer = setInterval(tick, intervalMs);

    return () => {
      cancelled = true;
      if (timer) clearInterval(timer);
    };
    // isTerminal/load are stable enough in practice for this hook's
    // purpose; re-running on every render would defeat the polling.
    // `generation` is a deliberate extra dependency: bumping it via
    // restart() is how a stopped interval gets re-armed.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [intervalMs, generation]);

  const restart = useCallback(() => setGeneration((g) => g + 1), []);

  return { data, error, loading, refetch: load as () => void, restart };
}
