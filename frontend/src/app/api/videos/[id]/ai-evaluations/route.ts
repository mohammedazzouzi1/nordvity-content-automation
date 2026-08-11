import { proxyToBackend } from "@/lib/backend-proxy";

export const dynamic = "force-dynamic";

// Proxies GET /api/v1/videos/{id}/ai-evaluations.
export async function GET(_req: Request, { params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return proxyToBackend(`/api/v1/videos/${id}/ai-evaluations`);
}
