import { getDb } from "@/lib/db";
import { error, handleError, json, readJson } from "@/lib/http";
import { SESSION_COOKIE, SESSION_MAX_AGE, cookieOptions, signSession } from "@/lib/session";
import { verifyUser } from "@/lib/users";
import { ValidationError } from "@/lib/validation";

export async function POST(request: Request) {
  try {
    const body = (await readJson(request)) as Record<string, unknown> | undefined;
    const email = typeof body?.email === "string" ? body.email.trim().toLowerCase() : "";
    const password = typeof body?.password === "string" ? body.password : "";
    if (!email || !password) throw new ValidationError("Email and password are required.");

    const user = await verifyUser(await getDb(), email, password);
    if (!user) return error("Wrong email or password.", 401);

    const response = json({ user });
    response.cookies.set(
      SESSION_COOKIE,
      await signSession({ userId: user.id, email: user.email }),
      cookieOptions(SESSION_MAX_AGE),
    );
    return response;
  } catch (err) {
    return handleError(err);
  }
}
