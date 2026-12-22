import { SignJWT, jwtVerify } from "jose";
import { createHmac } from "node:crypto";
import { cookies } from "next/headers";

export const SESSION_COOKIE = "notes_session";
const SESSION_DAYS = 7;

export interface Session {
  userId: number;
  email: string;
}

function secretKey(): Uint8Array {
  const secret = process.env.SESSION_SECRET;
  if (!secret || secret.length < 32) {
    throw new Error("SESSION_SECRET must be set to at least 32 characters");
  }
  if (process.env.PAAS_STORAGE) {
    const databaseUrl = process.env.DATABASE_URL;
    if (!databaseUrl) throw new Error("DATABASE_URL is required by the storage binding");
    // Customer IDs belong to one database. Prevent cookies surviving a rebind to another database.
    return createHmac("sha256", secret).update("vdc-notes-storage:").update(databaseUrl).digest();
  }
  return new TextEncoder().encode(secret);
}

/** Signed, stateless session token: any replica holding SESSION_SECRET can verify it. */
export async function signSession(session: Session): Promise<string> {
  return new SignJWT({ email: session.email })
    .setProtectedHeader({ alg: "HS256" })
    .setSubject(String(session.userId))
    .setIssuedAt()
    .setExpirationTime(`${SESSION_DAYS}d`)
    .sign(secretKey());
}

export async function verifySession(token: string | undefined): Promise<Session | null> {
  if (!token) return null;
  try {
    const { payload } = await jwtVerify(token, secretKey(), { algorithms: ["HS256"] });
    const userId = Number(payload.sub);
    if (!Number.isInteger(userId) || userId <= 0 || typeof payload.email !== "string") return null;
    return { userId, email: payload.email };
  } catch {
    return null;
  }
}

export function cookieOptions(maxAge: number) {
  return {
    httpOnly: true,
    sameSite: "lax" as const,
    // Campus URLs are plain HTTP, so Secure is opt-in.
    secure: process.env.COOKIE_SECURE === "true",
    path: "/",
    maxAge,
  };
}

export const SESSION_MAX_AGE = SESSION_DAYS * 24 * 60 * 60;

/** Session of the current request (server components and route handlers). */
export async function currentSession(): Promise<Session | null> {
  const store = await cookies();
  return verifySession(store.get(SESSION_COOKIE)?.value);
}
