import { proxyToBackend } from "@/lib/backend-proxy";

export const dynamic = "force-dynamic";

// Proxies POST /api/v1/sources/{id}/ingest (202, enqueues an IngestionJob).
export async function POST(_req: Request, { params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return proxyToBackend(`/api/v1/sources/${id}/ingest`, { method: "POST" });
}
