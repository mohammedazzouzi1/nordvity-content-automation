import { proxyToBackend } from "@/lib/backend-proxy";

export const dynamic = "force-dynamic";

// Proxies POST /api/v1/videos/{id}/download. The backend returns 200
// (file already exists, no-op) or 202 (freshly queued or already in
// flight) -- proxyToBackend forwards that status code through unchanged,
// which the client relies on to distinguish the two cases.
export async function POST(_req: Request, { params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return proxyToBackend(`/api/v1/videos/${id}/download`, { method: "POST" });
}
