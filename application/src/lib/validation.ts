/** Input validation shared by the API routes and the tests. */

export const LIMITS = {
  emailMax: 254,
  passwordMin: 8,
  passwordMax: 72, // bcrypt only uses the first 72 bytes
  titleMax: 200,
  bodyMax: 20_000,
} as const;

const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

export class ValidationError extends Error {}

export function parseCredentials(input: unknown): { email: string; password: string } {
  const data = (input ?? {}) as Record<string, unknown>;
  const email = typeof data.email === "string" ? data.email.trim().toLowerCase() : "";
  const password = typeof data.password === "string" ? data.password : "";
  if (!EMAIL.test(email) || email.length > LIMITS.emailMax) {
    throw new ValidationError("Enter a valid email address.");
  }
  if (password.length < LIMITS.passwordMin || Buffer.byteLength(password) > LIMITS.passwordMax) {
    throw new ValidationError(
      `Password must be ${LIMITS.passwordMin} to ${LIMITS.passwordMax} characters long.`,
    );
  }
  return { email, password };
}

export function parseNoteInput(
  input: unknown,
  { partial = false } = {},
): { title?: string; body?: string } {
  const data = (input ?? {}) as Record<string, unknown>;
  const out: { title?: string; body?: string } = {};

  if (data.title !== undefined || !partial) {
    if (typeof data.title !== "string" || !data.title.trim()) {
      throw new ValidationError("Title is required.");
    }
    if (data.title.length > LIMITS.titleMax) {
      throw new ValidationError(`Title must be at most ${LIMITS.titleMax} characters.`);
    }
    out.title = data.title.trim();
  }
  if (data.body !== undefined) {
    if (typeof data.body !== "string") throw new ValidationError("Body must be text.");
    if (data.body.length > LIMITS.bodyMax) {
      throw new ValidationError(`Body must be at most ${LIMITS.bodyMax} characters.`);
    }
    out.body = data.body;
  } else if (!partial) {
    out.body = "";
  }
  if (partial && out.title === undefined && out.body === undefined) {
    throw new ValidationError("Nothing to update.");
  }
  return out;
}

/** Parses a positive integer route id; returns null for anything else. */
export function parseId(raw: string): number | null {
  if (!/^[1-9][0-9]{0,9}$/.test(raw)) return null;
  const id = Number(raw);
  return id <= 2_147_483_647 ? id : null;
}
