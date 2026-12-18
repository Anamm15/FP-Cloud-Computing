import type { Db } from "./db";

/**
 * Per-customer SaaS usage for P5 (vdc_meter.py command metric).
 * API requests are counted per customer per UTC day in the shared database, so the
 * totals are correct no matter which replica served the request.
 */

export async function recordRequest(db: Db, userId: number): Promise<void> {
  try {
    await db.query(
      `INSERT INTO usage_daily (user_id, day, requests) VALUES ($1, $2::date, 1)
       ON CONFLICT (user_id, day) DO UPDATE SET requests = usage_daily.requests + 1`,
      [userId, new Date().toISOString().slice(0, 10)],
    );
  } catch (err) {
    // Metering must never break the customer's request.
    console.error("usage metering failed:", (err as Error).message);
  }
}

export interface CustomerUsage {
  customer_id: number;
  customer: string;
  notes: number;
  storage_bytes: number;
  api_requests: number;
}

/** Usage per customer. `since` (YYYY-MM-DD) limits the request count to days on or after it. */
export async function usageReport(db: Db, since?: string): Promise<CustomerUsage[]> {
  const { rows } = await db.query<{
    customer_id: number;
    customer: string;
    notes: string | number;
    storage_bytes: string | number;
    api_requests: string | number;
  }>(
    `SELECT u.id AS customer_id, u.email AS customer,
            COALESCE(n.notes, 0) AS notes,
            COALESCE(n.storage_bytes, 0) AS storage_bytes,
            COALESCE(r.api_requests, 0) AS api_requests
     FROM users u
     LEFT JOIN (
       SELECT user_id, COUNT(*) AS notes,
              SUM(OCTET_LENGTH(title) + OCTET_LENGTH(body)) AS storage_bytes
       FROM notes GROUP BY user_id
     ) n ON n.user_id = u.id
     LEFT JOIN (
       SELECT user_id, SUM(requests) AS api_requests
       FROM usage_daily WHERE day >= $1::date GROUP BY user_id
     ) r ON r.user_id = u.id
     ORDER BY u.email`,
    [since ?? "1970-01-01"],
  );
  return rows.map((r) => ({
    customer_id: r.customer_id,
    customer: r.customer,
    notes: Number(r.notes),
    storage_bytes: Number(r.storage_bytes),
    api_requests: Number(r.api_requests),
  }));
}
