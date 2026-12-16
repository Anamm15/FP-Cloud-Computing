import { getDb } from "@/lib/db";
import { error, handleError, json, readJson } from "@/lib/http";
import { createNote, listNotes } from "@/lib/notes";
import { currentSession } from "@/lib/session";
import { recordRequest } from "@/lib/usage";
import { parseNoteInput } from "@/lib/validation";

export const dynamic = "force-dynamic";

export async function GET() {
  try {
    const session = await currentSession();
    if (!session) return error("Not signed in.", 401);
    const db = await getDb();
    await recordRequest(db, session.userId);
    return json({ notes: await listNotes(db, session.userId) });
  } catch (err) {
    return handleError(err);
  }
}

export async function POST(request: Request) {
  try {
    const session = await currentSession();
    if (!session) return error("Not signed in.", 401);
    const input = parseNoteInput(await readJson(request));
    const db = await getDb();
    await recordRequest(db, session.userId);
    const note = await createNote(db, session.userId, {
      title: input.title as string,
      body: input.body ?? "",
    });
    return json({ note }, 201);
  } catch (err) {
    return handleError(err);
  }
}
