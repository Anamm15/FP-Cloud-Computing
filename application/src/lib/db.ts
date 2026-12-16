import { Pool } from "pg";
import { SCHEMA_SQL } from "./schema";

/** Minimal query interface: satisfied by a pg Pool and by pg-mem in tests. */
export interface Db {
  query<R = Record<string, unknown>>(text: string, params?: unknown[]): Promise<{ rows: R[] }>;
}

export class ConfigError extends Error {}

let pool: Pool | undefined;
let schemaReady: Promise<void> | undefined;

function createPool(): Pool {
  const connectionString = process.env.DATABASE_URL;
  if (!connectionString) throw new ConfigError("DATABASE_URL is not set");
  const p = new Pool({
    connectionString,
    // Small pool: each replica only has 0.25 vCPU / 128 MB.
    max: Number(process.env.DB_POOL_MAX ?? 3),
    idleTimeoutMillis: 30_000,
    connectionTimeoutMillis: 3_000,
  });
  // A dropped idle connection (e.g. the database container restarted) must not crash the replica.
  p.on("error", (err) => console.error("postgres pool error:", err.message));
  return p;
}

/** Shared database handle. Creates the pool and applies the schema once per process. */
export async function getDb(): Promise<Db> {
  pool ??= createPool();
  schemaReady ??= pool
    .query(SCHEMA_SQL)
    .then(() => undefined)
    .catch((err) => {
      schemaReady = undefined; // retry on the next request
      throw err;
    });
  await schemaReady;
  return pool as unknown as Db;
}

/** Applies the schema to an arbitrary handle (used by tests). */
export async function applySchema(db: Db): Promise<void> {
  await db.query(SCHEMA_SQL);
}
