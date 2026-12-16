import { beforeEach, describe, expect, it } from "vitest";
import type { Db } from "@/lib/db";
import { createNote, deleteNote, getNote, listNotes, updateNote } from "@/lib/notes";
import { createUser, type User } from "@/lib/users";
import { testDb } from "./helpers";

// Evidence for P4: two customers sign up and neither can see or change the other's data.
describe("tenant isolation between two customers", () => {
  let db: Db;
  let alice: User;
  let bob: User;

  beforeEach(async () => {
    db = await testDb();
    alice = await createUser(db, "alice@customer-a.test", "alice-password");
    bob = await createUser(db, "bob@customer-b.test", "bob-password");
  });

  it("lists only the caller's own notes", async () => {
    await createNote(db, alice.id, { title: "Alice plan", body: "secret A" });
    await createNote(db, bob.id, { title: "Bob plan", body: "secret B" });

    const aliceNotes = await listNotes(db, alice.id);
    const bobNotes = await listNotes(db, bob.id);

    expect(aliceNotes.map((n) => n.title)).toEqual(["Alice plan"]);
    expect(bobNotes.map((n) => n.title)).toEqual(["Bob plan"]);
  });

  it("cannot read another customer's note by id", async () => {
    const note = await createNote(db, alice.id, { title: "Private", body: "A only" });

    expect(await getNote(db, alice.id, note.id)).not.toBeNull();
    expect(await getNote(db, bob.id, note.id)).toBeNull();
  });

  it("cannot update another customer's note", async () => {
    const note = await createNote(db, alice.id, { title: "Original", body: "" });

    expect(await updateNote(db, bob.id, note.id, { title: "Hacked" })).toBeNull();
    expect((await getNote(db, alice.id, note.id))?.title).toBe("Original");
  });

  it("cannot delete another customer's note", async () => {
    const note = await createNote(db, alice.id, { title: "Keep me", body: "" });

    expect(await deleteNote(db, bob.id, note.id)).toBe(false);
    expect(await getNote(db, alice.id, note.id)).not.toBeNull();
  });

  it("lets the owner update and delete", async () => {
    const note = await createNote(db, alice.id, { title: "Draft", body: "v1" });

    const updated = await updateNote(db, alice.id, note.id, { body: "v2" });
    expect(updated?.title).toBe("Draft");
    expect(updated?.body).toBe("v2");

    expect(await deleteNote(db, alice.id, note.id)).toBe(true);
    expect(await listNotes(db, alice.id)).toEqual([]);
  });
});
