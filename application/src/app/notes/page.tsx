import { redirect } from "next/navigation";
import NotesBoard from "@/components/NotesBoard";
import { getDb } from "@/lib/db";
import { listNotes } from "@/lib/notes";
import { currentSession } from "@/lib/session";
import { recordRequest } from "@/lib/usage";

export default async function NotesPage() {
  const session = await currentSession();
  if (!session) redirect("/login");

  const db = await getDb();
  await recordRequest(db, session.userId);
  const notes = await listNotes(db, session.userId);

  return <NotesBoard initialNotes={notes} />;
}
