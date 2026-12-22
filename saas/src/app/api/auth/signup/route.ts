import { getDb } from "@/lib/db";
import { error, handleError, json, readJson } from "@/lib/http";
import { SESSION_COOKIE, SESSION_MAX_AGE, cookieOptions, signSession } from "@/lib/session";
import { createUser } from "@/lib/users";
import { parseCredentials } from "@/lib/validation";

export async function POST(request: Request) {
  try {
    const body = await readJson(request);
    if (body === undefined) return error("Expected a JSON body.", 400);
    const { email, password } = parseCredentials(body);
    const user = await createUser(await getDb(), email, password);
    const response = json({ user }, 201);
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
