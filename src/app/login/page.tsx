import { loginWithDiscord } from "../actions";
import { SITE_NAME } from "@/lib/site";

const messages: Record<string, string> = {
  NotInGuild: "You need to be in the guild's Discord server to log in. Everyone can still browse the flowers.",
  AccessDenied: "Login was cancelled or denied.",
  Configuration: "The site's login settings have a problem (often the Discord Client Secret or AUTH_SECRET).",
  OAuthCallbackError: "Discord rejected the login. Check the Discord Client ID and Client Secret in Vercel.",
  Callback: "Discord rejected the login. Check the Discord Client ID and Client Secret in Vercel.",
};

export const metadata = { title: "Log in" };

export default async function LoginPage({ searchParams }: PageProps<"/login">) {
  const { error } = await searchParams;
  const msg = typeof error === "string" ? `${messages[error] ?? "Login failed, please try again."} (code: ${error})` : null;
  return (
    <div className="mx-auto max-w-sm space-y-4 pt-10 text-center">
      <img src="/icon.svg" alt="" className="mx-auto h-24 w-24" />
      <h1 className="h1">{SITE_NAME}</h1>
      <p className="text-muted">Log in with the Discord account you use in the guild server.</p>
      {msg && <p className="rounded-lg border border-red-500/40 bg-red-500/10 p-3 text-sm text-red-200">{msg}</p>}
      <form action={loginWithDiscord}><button className="btn w-full">Log in with Discord</button></form>
    </div>
  );
}
