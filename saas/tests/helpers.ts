import { DataType, newDb } from "pg-mem";
import { applySchema, type Db } from "@/lib/db";

/** Fresh in-memory PostgreSQL with the app schema: no database server needed for tests. */
export async function testDb(): Promise<Db> {
  const mem = newDb();
  // pg-mem lacks some built-ins that real PostgreSQL has.
  mem.public.registerFunction({
    name: "octet_length",
    args: [DataType.text],
    returns: DataType.integer,
    implementation: (value: string) => Buffer.byteLength(value),
  });
  const { Pool } = mem.adapters.createPg();
  const db = new Pool() as unknown as Db;
  await applySchema(db);
  return db;
}
