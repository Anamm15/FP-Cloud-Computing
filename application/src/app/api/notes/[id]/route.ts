import { getDb } from "@/lib/db";
import { error, handleError, json, readJson } from "@/lib/http";
import { deleteNote, getNote, updateNote } from "@/lib/notes";
import { currentSession } from "@/lib/session";
import { recordRequest } from "@/lib/usage";
import { parseId, parseNoteInput } from "@/lib/validation";

export const dynamic = "force-dynamic";

type Context = { params: Promise<{ id: string }> };

// A note owned by another customer answers 404, exactly like a missing one,
// so ids of other tenants' notes cannot even be confirmed.
const NOT_FOUND = "Note not found.";

export async function GET(_request: Request, { params }: Context) {
  try {
    const session = await currentSession();
    if (!session) return error("Not signed in.", 401);
    const id = parseId((await params).id);
    if (id === null) return error(NOT_FOUND, 404);
    const db = await getDb();
    await recordRequest(db, session.userId);
    const note = await getNote(db, session.userId, id);
    return note ? json({ note }) : error(NOT_FOUND, 404);
  } catch (err) {
    return handleError(err);
  }
}

export async function PATCH(request: Request, { params }: Context) {
  try {
    const session = await currentSession();
    if (!session) return error("Not signed in.", 401);
    const id = parseId((await params).id);
    if (id === null) return error(NOT_FOUND, 404);
    const input = parseNoteInput(await readJson(request), { partial: true });
    const db = await getDb();
    await recordRequest(db, session.userId);
    const note = await updateNote(db, session.userId, id, input);
    return note ? json({ note }) : error(NOT_FOUND, 404);
  } catch (err) {
    return handleError(err);
  }
}

export async function DELETE(_request: Request, { params }: Context) {
  try {
    const session = await currentSession();
    if (!session) return error("Not signed in.", 401);
    const id = parseId((await params).id);
    if (id === null) return error(NOT_FOUND, 404);
    const db = await getDb();
    await recordRequest(db, session.userId);
    return (await deleteNote(db, session.userId, id)) ? json({ ok: true }) : error(NOT_FOUND, 404);
  } catch (err) {
    return handleError(err);
  }
}
