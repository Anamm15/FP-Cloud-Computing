import { json } from "@/lib/http";
import { SESSION_COOKIE, cookieOptions } from "@/lib/session";

export async function POST() {
  const response = json({ ok: true });
  response.cookies.set(SESSION_COOKIE, "", cookieOptions(0));
  return response;
}
