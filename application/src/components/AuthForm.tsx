"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

type Mode = "login" | "signup";

const COPY: Record<Mode, { title: string; submit: string; endpoint: string }> = {
  login: { title: "Log in", submit: "Log in", endpoint: "/api/auth/login" },
  signup: { title: "Create an account", submit: "Sign up", endpoint: "/api/auth/signup" },
};

export default function AuthForm({ mode }: { mode: Mode }) {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const copy = COPY[mode];

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const res = await fetch(copy.endpoint, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email, password }),
      });
      if (!res.ok) {
        const data = await res.json().catch(() => ({}));
        setError(data.error ?? `Request failed (${res.status}).`);
        return;
      }
      router.push("/notes");
      router.refresh();
    } catch {
      setError("Cannot reach the server. Check your connection.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="auth card">
      <h1>{copy.title}</h1>
      {error && <div className="alert">{error}</div>}
      <form onSubmit={onSubmit}>
        <div className="field">
          <label htmlFor="email">Email</label>
          <input
            id="email"
            type="email"
            autoComplete="email"
            required
            value={email}
            onChange={(e) => setEmail(e.target.value)}
          />
        </div>
        <div className="field">
          <label htmlFor="password">Password</label>
          <input
            id="password"
            type="password"
            autoComplete={mode === "login" ? "current-password" : "new-password"}
            minLength={mode === "signup" ? 8 : undefined}
            required
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
          {mode === "signup" && <small className="muted">At least 8 characters.</small>}
        </div>
        <button type="submit" className="btn btn-block" disabled={busy}>
          {busy ? "Please wait…" : copy.submit}
        </button>
      </form>
      <p className="muted" style={{ marginTop: 16, marginBottom: 0, fontSize: "0.9rem" }}>
        {mode === "login" ? (
          <>
            No account yet? <Link href="/signup">Sign up</Link>
          </>
        ) : (
          <>
            Already registered? <Link href="/login">Log in</Link>
          </>
        )}
      </p>
    </div>
  );
}
