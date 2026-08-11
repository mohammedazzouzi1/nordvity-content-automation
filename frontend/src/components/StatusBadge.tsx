const STATUS_COLORS: Record<string, string> = {
  // Job / ingestion statuses
  pending: "bg-zinc-200 text-zinc-700 dark:bg-zinc-700 dark:text-zinc-200",
  running: "bg-blue-100 text-blue-800 dark:bg-blue-900 dark:text-blue-200",
  completed: "bg-green-100 text-green-800 dark:bg-green-900 dark:text-green-200",
  failed: "bg-red-100 text-red-800 dark:bg-red-900 dark:text-red-200",
  // Video statuses
  discovered: "bg-zinc-200 text-zinc-700 dark:bg-zinc-700 dark:text-zinc-200",
  queued: "bg-zinc-200 text-zinc-700 dark:bg-zinc-700 dark:text-zinc-200",
  downloading: "bg-blue-100 text-blue-800 dark:bg-blue-900 dark:text-blue-200",
  downloaded: "bg-amber-100 text-amber-800 dark:bg-amber-900 dark:text-amber-200",
  ai_approved: "bg-teal-100 text-teal-800 dark:bg-teal-900 dark:text-teal-200",
  ai_rejected: "bg-orange-100 text-orange-800 dark:bg-orange-900 dark:text-orange-200",
  ai_review_required: "bg-purple-100 text-purple-800 dark:bg-purple-900 dark:text-purple-200",
  ai_failed: "bg-red-100 text-red-800 dark:bg-red-900 dark:text-red-200",
  accepted: "bg-green-100 text-green-800 dark:bg-green-900 dark:text-green-200",
  rejected: "bg-red-100 text-red-800 dark:bg-red-900 dark:text-red-200",
  processing: "bg-blue-100 text-blue-800 dark:bg-blue-900 dark:text-blue-200",
  processed: "bg-green-100 text-green-800 dark:bg-green-900 dark:text-green-200",
  // AI decision (AIEvaluation.decision), distinct from Video.status
  approved: "bg-teal-100 text-teal-800 dark:bg-teal-900 dark:text-teal-200",
  review_required: "bg-purple-100 text-purple-800 dark:bg-purple-900 dark:text-purple-200",
  // Source.is_active, rendered as a status badge for consistency
  active: "bg-green-100 text-green-800 dark:bg-green-900 dark:text-green-200",
  inactive: "bg-zinc-200 text-zinc-700 dark:bg-zinc-700 dark:text-zinc-200",
};

const FALLBACK_COLOR = "bg-zinc-200 text-zinc-700 dark:bg-zinc-700 dark:text-zinc-200";

export function StatusBadge({ status }: { status: string }) {
  const color = STATUS_COLORS[status] ?? FALLBACK_COLOR;
  return (
    <span
      className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium capitalize ${color}`}
    >
      {status}
    </span>
  );
}
