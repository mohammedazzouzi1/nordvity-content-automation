import { proxyBinaryToBackend } from "@/lib/backend-proxy";

export const dynamic = "force-dynamic";

// Proxies GET /api/v1/videos/{id}/file -- binary video bytes, not JSON.
export async function GET(req: Request, { params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return proxyBinaryToBackend(`/api/v1/videos/${id}/file`, req);
}
