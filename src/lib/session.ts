import "server-only";
import { redirect } from "next/navigation";
import { eq } from "drizzle-orm";
import { auth } from "@/auth";
import { db, t } from "@/db";
import { getSetting } from "./settings";

/** What the bot last reported: role ids for ADMIN_ROLE_NAMES (President, Vice President) and who holds them. */
export type AdminInfo = { roleIds: string[]; userIds: string[]; roleNames: string[]; missing?: string[]; at?: string; modRoleIds?: string[] };

/** Discord accounts given admin by name (`/admin_add` in Discord or the Admin page), on top of the roles. */
export type ExtraAdmin = { id: string; name: string; by?: string; at?: string };
export const getExtraAdmins = async () => (await getSetting<ExtraAdmin[]>("extraAdmins")) ?? [];

export const envAdminIds = () => (process.env.ADMIN_DISCORD_IDS ?? "").split(",").map((x) => x.trim()).filter(Boolean);

/**
 * The logged-in Discord user. Everyone who can log in is a member of the guild's Discord server.
 * Admins: President / Vice President (as reported by the bot), accounts added with /admin_add, or ADMIN_DISCORD_IDS.
 */
export async function getViewer() {
  const session = await auth().catch((e) => {
    console.error("[auth]", e);
    return null;
  });
  if (!session?.discordId) return null;
  const [player] = await db.select().from(t.players).where(eq(t.players.discordId, session.discordId)).catch(() => []);
  const [info, extra] = await Promise.all([getSetting<AdminInfo>("adminInfo"), getExtraAdmins()]);
  const isAdmin = envAdminIds().includes(session.discordId)
    || extra.some((a) => a.id === session.discordId)
    || !!info?.userIds?.includes(session.discordId)
    || !!info?.roleIds?.some((id) => session.roles.includes(id));
  // Moderators (MOD_ROLE_NAMES, default "Moderator") may post G-Comp screenshots and name cards.
  const isMod = isAdmin || !!info?.modRoleIds?.some((id) => session.roles.includes(id));
  return { session, player: player ?? null, isAdmin, isMod };
}

export async function requireViewer() {
  const v = await getViewer();
  if (!v) redirect("/login");
  return v;
}

export async function requireMod() {
  const v = await requireViewer();
  if (!v.isMod) redirect("/gcomp");
  return v;
}

export async function requireAdmin() {
  const v = await requireViewer();
  if (!v.isAdmin) redirect("/");
  return v;
}
