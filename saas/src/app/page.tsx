import Link from "next/link";
import { currentSession } from "@/lib/session";

// Landing page. Must answer 200 without the database: the PaaS readiness probe
// (`wget /`) and the pipeline smoke test both request "/".
export default async function Home() {
  const session = await currentSession().catch(() => null);

  return (
    <>
      <section className="hero">
        <h1>Your notes, kept private version 2.0</h1>
        <p>
          A multi-tenant notes service running on our own cloud: IaaS and containers at the
          bottom, our PaaS in the middle, and this SaaS on top.
        </p>
        {session ? (
          <Link href="/notes" className="btn">
            Open my notes
          </Link>
        ) : (
          <div style={{ display: "flex", gap: 10, justifyContent: "center" }}>
            <Link href="/signup" className="btn">
              Create an account
            </Link>
            <Link href="/login" className="btn btn-secondary">
              Log in
            </Link>
          </div>
        )}
      </section>

      <section className="features">
        <div className="card">
          <h3>Isolated per customer</h3>
          <p>Every query is scoped to your account. Nobody else can see or edit your notes.</p>
        </div>
        <div className="card">
          <h3>Highly available</h3>
          <p>Replicas run on different spokes behind the PaaS router, so a lost laptop is survivable.</p>
        </div>
        <div className="card">
          <h3>Metered</h3>
          <p>Notes, storage, and API requests are measured per customer for billing.</p>
        </div>
      </section>
    </>
  );
}
