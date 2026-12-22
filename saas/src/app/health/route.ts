import { getDb } from "@/lib/db";

export const dynamic = "force-dynamic";

/**
 * Health endpoint used by the release pipeline smoke test (`curl $url/health`).
 * 200 only when this replica can reach the shared database, so a broken DATABASE_URL
 * fails the staging/production check and triggers the pipeline's rollback.
 */
export async function GET() {
  try {
    const db = await getDb();
    await db.query("SELECT 1");
    return new Response("ok\n", {
      status: 200,
      headers: { "Content-Type": "text/plain; charset=utf-8", "Cache-Control": "no-store" },
    });
  } catch (err) {
    console.error("health check failed:", (err as Error).message);
    return new Response("database unavailable\n", {
      status: 503,
      headers: { "Content-Type": "text/plain; charset=utf-8", "Cache-Control": "no-store" },
    });
  }
}
