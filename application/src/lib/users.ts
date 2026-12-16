import bcrypt from "bcryptjs";
import type { Db } from "./db";

export interface User {
  id: number;
  email: string;
}

// Cost 10 keeps a hash around 100 ms on a 0.25 vCPU replica.
const BCRYPT_COST = 10;

export class EmailTakenError extends Error {}

let dummyHash: string | undefined;

export async function createUser(db: Db, email: string, password: string): Promise<User> {
  const passwordHash = await bcrypt.hash(password, BCRYPT_COST);
  try {
    const { rows } = await db.query<User>(
      "INSERT INTO users (email, password_hash) VALUES ($1, $2) RETURNING id, email",
      [email, passwordHash],
    );
    return rows[0];
  } catch (err) {
    if (isUniqueViolation(err)) throw new EmailTakenError("That email is already registered.");
    throw err;
  }
}

/** Returns the user when the email and password match, otherwise null. */
export async function verifyUser(db: Db, email: string, password: string): Promise<User | null> {
  const { rows } = await db.query<User & { password_hash: string }>(
    "SELECT id, email, password_hash FROM users WHERE email = $1",
    [email],
  );
  const row = rows[0];
  if (!row) {
    // Spend comparable time so response timing does not reveal which emails exist.
    dummyHash ??= await bcrypt.hash("timing-equalizer", BCRYPT_COST);
    await bcrypt.compare(password, dummyHash);
    return null;
  }
  if (!(await bcrypt.compare(password, row.password_hash))) return null;
  return { id: row.id, email: row.email };
}

export async function getUser(db: Db, id: number): Promise<User | null> {
  const { rows } = await db.query<User>("SELECT id, email FROM users WHERE id = $1", [id]);
  return rows[0] ?? null;
}

function isUniqueViolation(err: unknown): boolean {
  const e = err as { code?: string; message?: string };
  return e?.code === "23505" || /duplicate key|unique/i.test(e?.message ?? "");
}
