import { describe, expect, it } from "vitest";
import { createNote } from "@/lib/notes";
import { recordRequest, usageReport } from "@/lib/usage";
import { createUser } from "@/lib/users";
import { testDb } from "./helpers";

describe("per-customer usage (P5 metering)", () => {
  it("reports notes, storage, and API requests per customer", async () => {
    const db = await testDb();
    const a = await createUser(db, "a@customer-a.test", "password-a");
    const b = await createUser(db, "b@customer-b.test", "password-b");

    await createNote(db, a.id, { title: "abc", body: "12345" });
    await createNote(db, a.id, { title: "x", body: "" });
    await recordRequest(db, a.id);
    await recordRequest(db, a.id);
    await recordRequest(db, b.id);

    expect(await usageReport(db)).toEqual([
      { customer_id: a.id, customer: "a@customer-a.test", notes: 2, storage_bytes: 9, api_requests: 2 },
      { customer_id: b.id, customer: "b@customer-b.test", notes: 0, storage_bytes: 0, api_requests: 1 },
    ]);
  });
});
