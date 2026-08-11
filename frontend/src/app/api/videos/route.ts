import type { NextRequest } from "next/server";

import { proxyToBackend } from "@/lib/backend-proxy";

export const dynamic = "force-dynamic";

// Proxies GET /api/v1/videos, forwarding the existing status/source_id/
// limit/offset query params as-is.
export async function GET(req: NextRequest) {
  return proxyToBackend(`/api/v1/videos${req.nextUrl.search}`);
}
