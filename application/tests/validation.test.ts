import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { signSession, verifySession } from "@/lib/session";
import { parseCredentials, parseId, parseNoteInput, ValidationError } from "@/lib/validation";

describe("validation", () => {
  it("normalizes credentials", () => {
    expect(parseCredentials({ email: "  Alice@Example.TEST ", password: "12345678" })).toEqual({
      email: "alice@example.test",
      password: "12345678",
    });
  });

  it("rejects bad credentials", () => {
    expect(() => parseCredentials({ email: "not-an-email", password: "12345678" })).toThrow(
      ValidationError,
    );
    expect(() => parseCredentials({ email: "a@b.co", password: "short" })).toThrow(ValidationError);
    expect(() => parseCredentials(undefined)).toThrow(ValidationError);
  });

  it("requires a note title and limits sizes", () => {
    expect(parseNoteInput({ title: " Hi " })).toEqual({ title: "Hi", body: "" });
    expect(() => parseNoteInput({ title: "   " })).toThrow(ValidationError);
    expect(() => parseNoteInput({ title: "x".repeat(201) })).toThrow(ValidationError);
    expect(() => parseNoteInput({ title: "ok", body: "x".repeat(20_001) })).toThrow(
      ValidationError,
    );
  });

  it("accepts partial updates", () => {
    expect(parseNoteInput({ body: "new" }, { partial: true })).toEqual({ body: "new" });
    expect(() => parseNoteInput({}, { partial: true })).toThrow(ValidationError);
  });

  it("parses only positive integer ids", () => {
    expect(parseId("42")).toBe(42);
    for (const bad of ["0", "-1", "1.5", "abc", "1 OR 1=1", "99999999999"]) {
      expect(parseId(bad)).toBeNull();
    }
  });
});

describe("session tokens", () => {
  const original = process.env.SESSION_SECRET;
  beforeEach(() => {
    process.env.SESSION_SECRET = "test-secret-that-is-at-least-32-characters";
  });
  afterEach(() => {
    process.env.SESSION_SECRET = original;
  });

  it("round-trips a signed session", async () => {
    const token = await signSession({ userId: 7, email: "a@b.co" });
    expect(await verifySession(token)).toEqual({ userId: 7, email: "a@b.co" });
  });

  it("rejects tampered or foreign tokens", async () => {
    const token = await signSession({ userId: 7, email: "a@b.co" });
    expect(await verifySession(token.slice(0, -2) + "xx")).toBeNull();
    expect(await verifySession("garbage")).toBeNull();
    expect(await verifySession(undefined)).toBeNull();

    process.env.SESSION_SECRET = "a-different-secret-also-32-characters-long";
    expect(await verifySession(token)).toBeNull();
  });
});
