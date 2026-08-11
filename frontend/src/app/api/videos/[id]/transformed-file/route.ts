import { proxyBinaryToBackend } from "@/lib/backend-proxy";

export const dynamic = "force-dynamic";

// Proxies GET /api/v1/videos/{id}/transformed-file -- binary video bytes,
// not JSON. Mirrors src/app/api/videos/[id]/file/route.ts for the
// original download; this one streams the transform output instead.
export async function GET(req: Request, { params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return proxyBinaryToBackend(`/api/v1/videos/${id}/transformed-file`, req);
}
