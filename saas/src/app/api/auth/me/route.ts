import { error, json } from "@/lib/http";
import { currentSession } from "@/lib/session";

export const dynamic = "force-dynamic";

export async function GET() {
  const session = await currentSession();
  if (!session) return error("Not signed in.", 401);
  return json({ user: { id: session.userId, email: session.email } });
}
