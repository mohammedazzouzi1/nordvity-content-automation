import { proxyToBackend } from "@/lib/backend-proxy";

export const dynamic = "force-dynamic";

// Proxies GET /api/v1/sources/{id}/ingestion-jobs.
export async function GET(_req: Request, { params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return proxyToBackend(`/api/v1/sources/${id}/ingestion-jobs`);
}
