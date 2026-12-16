"use client";

import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import type { Note } from "@/lib/notes";

type Draft = { id: number | null; title: string; body: string };
const EMPTY: Draft = { id: null, title: "", body: "" };

export default function NotesBoard({ initialNotes }: { initialNotes: Note[] }) {
  const router = useRouter();
  const [notes, setNotes] = useState<Note[]>(initialNotes);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function call(url: string, init: RequestInit): Promise<Record<string, unknown> | null> {
    const res = await fetch(url, {
      ...init,
      headers: { "Content-Type": "application/json", ...init.headers },
    });
    if (res.status === 401) {
      router.push("/login");
      return null;
    }
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.error ?? `Request failed (${res.status}).`);
    return data;
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!draft) return;
    setBusy(true);
    setError(null);
    try {
      const payload = JSON.stringify({ title: draft.title, body: draft.body });
      if (draft.id === null) {
        const data = await call("/api/notes", { method: "POST", body: payload });
        if (data) setNotes((list) => [data.note as Note, ...list]);
      } else {
        const data = await call(`/api/notes/${draft.id}`, { method: "PATCH", body: payload });
        if (data) {
          const updated = data.note as Note;
          setNotes((list) => [updated, ...list.filter((n) => n.id !== updated.id)]);
        }
      }
      setDraft(null);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function remove(note: Note) {
    if (!window.confirm(`Delete "${note.title}"?`)) return;
    setError(null);
    try {
      const data = await call(`/api/notes/${note.id}`, { method: "DELETE" });
      if (data) setNotes((list) => list.filter((n) => n.id !== note.id));
      if (draft?.id === note.id) setDraft(null);
    } catch (err) {
      setError((err as Error).message);
    }
  }

  return (
    <>
      <div className="toolbar">
        <h1>My notes</h1>
        {!draft && (
          <button type="button" className="btn" onClick={() => setDraft(EMPTY)}>
            + New note
          </button>
        )}
      </div>

      {error && <div className="alert">{error}</div>}

      {draft && (
        <form className="card editor" onSubmit={save}>
          <div className="field">
            <label htmlFor="title">Title</label>
            <input
              id="title"
              required
              maxLength={200}
              value={draft.title}
              onChange={(e) => setDraft({ ...draft, title: e.target.value })}
              autoFocus
            />
          </div>
          <div className="field">
            <label htmlFor="body">Note</label>
            <textarea
              id="body"
              maxLength={20000}
              value={draft.body}
              onChange={(e) => setDraft({ ...draft, body: e.target.value })}
            />
          </div>
          <div className="editor-actions">
            <button type="button" className="btn btn-secondary" onClick={() => setDraft(null)}>
              Cancel
            </button>
            <button type="submit" className="btn" disabled={busy}>
              {busy ? "Saving…" : draft.id === null ? "Add note" : "Save changes"}
            </button>
          </div>
        </form>
      )}

      {notes.length === 0 ? (
        <div className="card empty">No notes yet. Create your first one.</div>
      ) : (
        <div className="notes-grid">
          {notes.map((note) => (
            <article key={note.id} className="card note">
              <h3>{note.title}</h3>
              {note.body && <div className="note-body">{note.body}</div>}
              <div className="note-meta">Updated {new Date(note.updated_at).toLocaleString()}</div>
              <div className="note-actions">
                <button
                  type="button"
                  className="btn btn-secondary"
                  onClick={() => setDraft({ id: note.id, title: note.title, body: note.body })}
                >
                  Edit
                </button>
                <button type="button" className="btn btn-danger" onClick={() => remove(note)}>
                  Delete
                </button>
              </div>
            </article>
          ))}
        </div>
      )}
    </>
  );
}
