import { hostname } from "node:os";
import type { Metadata } from "next";
import Link from "next/link";
import LogoutButton from "@/components/LogoutButton";
import { currentSession } from "@/lib/session";
import "./globals.css";

export const metadata: Metadata = {
  title: "VDC Notes",
  description: "Multi-tenant notes app running on the VDC PaaS",
};

// Rendered per request: the header depends on the session cookie and the footer shows
// which replica (container hostname) served the page, useful when demoing scaling.
export const dynamic = "force-dynamic";

export default async function RootLayout({ children }: { children: React.ReactNode }) {
  const session = await currentSession().catch(() => null);

  return (
    <html lang="en">
      <body>
        <header className="header">
          <div className="container">
            <Link href="/" className="brand">
              VDC Notes
            </Link>
            <nav className="nav">
              {session ? (
                <>
                  <Link href="/notes">My notes</Link>
                  <span className="muted">{session.email}</span>
                  <LogoutButton />
                </>
              ) : (
                <>
                  <Link href="/login">Log in</Link>
                  <Link href="/signup" className="btn">
                    Sign up
                  </Link>
                </>
              )}
            </nav>
          </div>
        </header>
        <main>
          <div className="container">{children}</div>
        </main>
        <footer className="footer">
          <div className="container">Served by replica {hostname()}</div>
        </footer>
      </body>
    </html>
  );
}
