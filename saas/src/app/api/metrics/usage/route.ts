import { timingSafeEqual } from "node:crypto";
import { getDb } from "@/lib/db";
import { error, handleError, json } from "@/lib/http";
import { usageReport } from "@/lib/usage";

export const dynamic = "force-dynamic";

/**
 * Per-customer usage for the provider's meter (P5):
 *   curl -H "Authorization: Bearer $METRICS_TOKEN" "$url/api/metrics/usage?since=2026-12-01"
 * Disabled (404) unless METRICS_TOKEN is configured.
 */
export async function GET(request: Request) {
  const expected = process.env.METRICS_TOKEN;
  if (!expected) return error("Not found.", 404);
  const given = request.headers.get("authorization")?.match(/^Bearer ([^\s]+)$/i)?.[1] ?? "";
  if (!safeEqual(given, expected)) return error("Unauthorized.", 401);

  const since = new URL(request.url).searchParams.get("since") ?? undefined;
  if (since !== undefined && !/^\d{4}-\d{2}-\d{2}$/.test(since)) {
    return error("since must be YYYY-MM-DD.", 400);
  }
  try {
    const customers = await usageReport(await getDb(), since);
    return json({ app: "notes", since: since ?? null, customers });
  } catch (err) {
    return handleError(err);
  }
}

function safeEqual(a: string, b: string): boolean {
  const left = Buffer.from(a);
  const right = Buffer.from(b);
  return left.length === right.length && timingSafeEqual(left, right);
}
