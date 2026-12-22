import { describe, expect, it } from "vitest";
import { createUser, EmailTakenError, verifyUser } from "@/lib/users";
import { testDb } from "./helpers";

describe("accounts", () => {
  it("signs up and logs in with the right password only", async () => {
    const db = await testDb();
    const user = await createUser(db, "carol@example.test", "correct-horse");

    expect(await verifyUser(db, "carol@example.test", "correct-horse")).toEqual(user);
    expect(await verifyUser(db, "carol@example.test", "wrong-password")).toBeNull();
    expect(await verifyUser(db, "nobody@example.test", "correct-horse")).toBeNull();
  });

  it("stores a hash, never the password", async () => {
    const db = await testDb();
    await createUser(db, "dave@example.test", "plain-text-pw");
    const { rows } = await db.query<{ password_hash: string }>("SELECT password_hash FROM users");

    expect(rows[0].password_hash).not.toContain("plain-text-pw");
    expect(rows[0].password_hash).toMatch(/^\$2[aby]\$10\$/);
  });

  it("rejects a duplicate email", async () => {
    const db = await testDb();
    await createUser(db, "erin@example.test", "password-one");

    await expect(createUser(db, "erin@example.test", "password-two")).rejects.toBeInstanceOf(
      EmailTakenError,
    );
  });
});
