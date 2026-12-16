import type { Db } from "./db";

/**
 * Notes repository. Tenant isolation lives here: every statement is scoped by the
 * authenticated user's id, so a customer can never read or change another customer's
 * notes, even by guessing note ids (a foreign id behaves exactly like a missing one).
 */

export interface Note {
  id: number;
  title: string;
  body: string;
  created_at: string;
  updated_at: string;
}

const COLUMNS = "id, title, body, created_at, updated_at";

export async function listNotes(db: Db, userId: number): Promise<Note[]> {
  const { rows } = await db.query<Note>(
    `SELECT ${COLUMNS} FROM notes WHERE user_id = $1 ORDER BY updated_at DESC, id DESC`,
    [userId],
  );
  return rows.map(normalize);
}

export async function getNote(db: Db, userId: number, id: number): Promise<Note | null> {
  const { rows } = await db.query<Note>(
    `SELECT ${COLUMNS} FROM notes WHERE id = $1 AND user_id = $2`,
    [id, userId],
  );
  return rows[0] ? normalize(rows[0]) : null;
}

export async function createNote(
  db: Db,
  userId: number,
  input: { title: string; body: string },
): Promise<Note> {
  const { rows } = await db.query<Note>(
    `INSERT INTO notes (user_id, title, body) VALUES ($1, $2, $3) RETURNING ${COLUMNS}`,
    [userId, input.title, input.body],
  );
  return normalize(rows[0]);
}

export async function updateNote(
  db: Db,
  userId: number,
  id: number,
  input: { title?: string; body?: string },
): Promise<Note | null> {
  const current = await getNote(db, userId, id);
  if (!current) return null;
  const { rows } = await db.query<Note>(
    `UPDATE notes SET title = $1, body = $2, updated_at = now()
     WHERE id = $3 AND user_id = $4 RETURNING ${COLUMNS}`,
    [input.title ?? current.title, input.body ?? current.body, id, userId],
  );
  return rows[0] ? normalize(rows[0]) : null;
}

export async function deleteNote(db: Db, userId: number, id: number): Promise<boolean> {
  const { rows } = await db.query<{ id: number }>(
    "DELETE FROM notes WHERE id = $1 AND user_id = $2 RETURNING id",
    [id, userId],
  );
  return rows.length > 0;
}

function normalize(row: Note): Note {
  return {
    id: Number(row.id),
    title: row.title,
    body: row.body,
    created_at: toIso(row.created_at),
    updated_at: toIso(row.updated_at),
  };
}

function toIso(value: unknown): string {
  return value instanceof Date ? value.toISOString() : String(value);
}
