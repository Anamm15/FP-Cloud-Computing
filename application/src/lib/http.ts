import { NextResponse } from "next/server";
import { ConfigError } from "./db";
import { ValidationError } from "./validation";
import { EmailTakenError } from "./users";

export function json(data: unknown, status = 200): NextResponse {
  return NextResponse.json(data, { status, headers: { "Cache-Control": "no-store" } });
}

export function error(message: string, status: number): NextResponse {
  return json({ error: message }, status);
}

/** Reads a JSON body; returns undefined when the body is missing or malformed. */
export async function readJson(request: Request): Promise<unknown> {
  try {
    return await request.json();
  } catch {
    return undefined;
  }
}

function isDatabaseUnavailable(err: unknown): boolean {
  const e = err as { code?: string; message?: string };
  return (
    ["ECONNREFUSED", "ENOTFOUND", "ETIMEDOUT", "EHOSTUNREACH", "57P03"].includes(e?.code ?? "") ||
    /timeout exceeded when trying to connect|Connection terminated/i.test(e?.message ?? "")
  );
}

/** Maps known errors to HTTP responses and logs the rest. */
export function handleError(err: unknown): NextResponse {
  if (err instanceof ValidationError) return error(err.message, 400);
  if (err instanceof EmailTakenError) return error(err.message, 409);
  if (err instanceof ConfigError) {
    console.error(err.message);
    return error("Service is not configured.", 503);
  }
  if (isDatabaseUnavailable(err)) {
    console.error("database unavailable:", (err as Error).message);
    return error("Database is unavailable. Try again shortly.", 503);
  }
  console.error("unexpected error:", err);
  return error("Internal server error.", 500);
}
