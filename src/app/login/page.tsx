import { loginWithDiscord } from "../actions";
import { headers } from "next/headers";
import { SITE_NAME } from "@/lib/site";
import { getSetting } from "@/lib/settings";
import type { AuthProblem } from "@/auth";

// Browsers built into other apps (Discord, Facebook/Messenger, Instagram, Android web views…).
const IN_APP = /Discord|FBAN|FBAV|FB_IAB|Instagram|Snapchat|Line\/|MicroMessenger|; wv\)|GSA\//;

const messages: Record<string, string> = {
  NotInGuild: "You need to be in the guild's Discord server to log in. Everyone can still browse the flowers.",
  AccessDenied: "Login was cancelled or denied.",
  Configuration: "Login didn't finish. This usually happens when the site is open inside another app (Discord, Messenger…) or the login jumped to a different browser. Open the site in Safari or Chrome and try again.",
  OAuthCallbackError: "Discord rejected the login. Check the Discord Client ID and Client Secret in Vercel.",
  Callback: "Discord rejected the login. Check the Discord Client ID and Client Secret in Vercel.",
};

export const metadata = { title: "Log in" };

export default async function LoginPage({ searchParams }: PageProps<"/login">) {
  const { error } = await searchParams;
  const h = await headers();
  const inApp = IN_APP.test(h.get("user-agent") ?? "");
  const host = h.get("host") ?? "the site";
  // The real reason for a failed login in the last few minutes (no secrets in it), so people can pass it on.
  const recent = error ? ((await getSetting<AuthProblem[]>("authProblems").catch(() => null)) ?? [])[0] : undefined;
  const reason = recent && isRecent(recent.at) ? recent : undefined;
  const msg = typeof error === "string" ? `${messages[error] ?? "Login failed, please try again."} (code: ${error})` : null;
  return (
    <div className="mx-auto max-w-sm space-y-4 pt-10 text-center">
      <img src="/icon.svg" alt="" className="mx-auto h-24 w-24" />
      <h1 className="h1">{SITE_NAME}</h1>
      <p className="text-muted">Log in with the Discord account you use in the guild server.</p>
      {msg && (
        <div className="rounded-lg border border-red-500/40 bg-red-500/10 p-3 text-sm text-red-200">
          <p>{msg}</p>
          {reason && <p className="mt-2 break-words font-mono text-xs opacity-80">Details for an admin: {reason.type}{reason.detail ? `: ${reason.detail}` : ""}</p>}
        </div>
      )}
      {inApp && (
        <p className="rounded-lg border border-accent/40 bg-accent/10 p-3 text-sm">
          You&apos;re in another app&apos;s browser, where Discord login often fails. Open <b>{host}</b> in
          Safari or Chrome (tap ⋯ or the share button → <i>Open in browser</i>).
        </p>
      )}
      <form action={loginWithDiscord}><button className="btn w-full">Log in with Discord</button></form>
    </div>
  );
}

/** Within the last 5 minutes (only show the reason to the person whose login just failed). */
function isRecent(at: string) {
  return Date.now() - new Date(at).getTime() < 5 * 60_000;
}
