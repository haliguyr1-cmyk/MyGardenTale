import NextAuth from "next-auth";
import Discord from "next-auth/providers/discord";
import { eq } from "drizzle-orm";

declare module "next-auth" {
  interface Session {
    discordId: string;
    roles: string[];
  }
}

// One or more server ids, comma-separated. Only members of these servers can log in.
const GUILD_IDS = (process.env.DISCORD_GUILD_ID ?? "").split(",").map((s) => s.trim()).filter(Boolean);

/** The member's role ids across the allowed servers, or null if they're in none of them. */
async function fetchGuildRoles(accessToken: string): Promise<string[] | null> {
  if (!GUILD_IDS.length) return [];
  let found = false;
  const roles: string[] = [];
  for (const id of GUILD_IDS) {
    const res = await fetch(`https://discord.com/api/v10/users/@me/guilds/${id}/member`, {
      headers: { Authorization: `Bearer ${accessToken}` },
    });
    if (!res.ok) continue;
    found = true;
    const body = (await res.json()) as { roles?: string[] };
    roles.push(...(body.roles ?? []));
  }
  return found ? roles : null;
}

/** A failed login, kept so admins can see why (the login page only ever gets a vague code). */
export type AuthProblem = { type: string; detail: string; at: string };

async function recordProblem(error: Error) {
  try {
    const { getSetting, setSetting } = await import("@/lib/settings");
    const e = error as Error & { type?: string; cause?: { err?: Error } | Error };
    const cause = (e.cause && "err" in e.cause ? e.cause.err : e.cause) as Error | undefined;
    const detail = (cause?.message || e.message || "").replace(/\s+/g, " ").slice(0, 200);
    const list = (await getSetting<AuthProblem[]>("authProblems")) ?? [];
    await setSetting("authProblems", [{ type: e.type ?? e.name, detail, at: new Date().toISOString() }, ...list].slice(0, 15));
  } catch {
    // never let logging break login
  }
}

export const { handlers, auth, signIn, signOut } = NextAuth({
  logger: {
    error(error) {
      console.error("[auth]", error);
      void recordProblem(error);
    },
  },
  providers: [Discord({
    authorization: { params: { scope: "identify guilds.members.read" } },
    // On iPhones, Discord's app often finishes the login and sends people back to a different browser
    // (Safari instead of the in-app one). The usual one-time PKCE/state check lives in a cookie of the
    // first browser, so it went missing and the login failed with "Configuration". Without it the login
    // finishes in whichever browser Discord opens. Codes are still useless without our client secret.
    checks: ["none"],
  })],
  session: { strategy: "jwt" },
  trustHost: true,
  pages: { signIn: "/login", error: "/login" },
  callbacks: {
    async signIn({ account }) {
      if (account?.provider !== "discord" || !account.access_token) return false;
      const roles = await fetchGuildRoles(account.access_token);
      if (roles === null) return "/login?error=NotInGuild";
      (account as Record<string, unknown>).mgtRoles = roles;
      return true;
    },
    async jwt({ token, account, profile }) {
      if (account && profile) {
        token.discordId = account.providerAccountId;
        token.roles = (account as Record<string, unknown>).mgtRoles ?? [];
        // Keep the Discord name and avatar on the linked player current. Never block login on this.
        try {
          const { db, t } = await import("@/db");
          const p = profile as { global_name?: string; username?: string; image_url?: string };
          await db.update(t.players).set({ discordName: p.global_name ?? p.username ?? null, avatarUrl: p.image_url ?? null, isMember: true })
            .where(eq(t.players.discordId, account.providerAccountId));
        } catch (e) {
          console.error("[auth] could not update player:", e);
        }
      }
      return token;
    },
    session({ session, token }) {
      session.discordId = token.discordId as string;
      session.roles = (token.roles as string[]) ?? [];
      return session;
    },
  },
});
