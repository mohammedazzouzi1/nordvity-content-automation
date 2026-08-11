import { proxyToBackend } from "@/lib/backend-proxy";

export const dynamic = "force-dynamic";

// Proxies GET /api/v1/partners. PartnerRead already embeds each
// partner's sources, so this single call is enough to drive the
// Sources screen -- no separate "list all sources" endpoint exists or
// is needed.
export async function GET() {
  return proxyToBackend("/api/v1/partners");
}
