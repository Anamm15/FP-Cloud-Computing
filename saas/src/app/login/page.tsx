import { redirect } from "next/navigation";
import AuthForm from "@/components/AuthForm";
import { currentSession } from "@/lib/session";

export default async function LoginPage() {
  if (await currentSession().catch(() => null)) redirect("/notes");
  return <AuthForm mode="login" />;
}
