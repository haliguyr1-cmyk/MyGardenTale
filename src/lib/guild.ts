import "server-only";
import { and, asc, desc, eq, gte, inArray } from "drizzle-orm";
import { db, t } from "@/db";

export const ROLE_LABEL: Record<string, string> = { PREZ: "President", VP: "Vice President", STEW: "Steward", ELITE: "Elite", MEMB: "Member" };
export const ROLE_ORDER = ["PREZ", "VP", "STEW", "ELITE", "MEMB"];
export const GUILD_NAME = process.env.GUILD_NAME ?? "QUEENS";

const addDays = (d: string, n: number) => new Date(Date.parse(d + "T12:00:00Z") + n * 86_400_000).toISOString().slice(0, 10);

/** The roster with each member's last 7 days of construction and their latest G-Comp numbers. */
export async function roster() {
  const members = await db.select().from(t.players).where(eq(t.players.guildStatus, "member"));
  if (!members.length) return { members: [], lastDay: null as string | null };
  const ids = members.map((m) => m.id);
  const [latest] = await db.select({ day: t.memberDays.day }).from(t.memberDays).where(inArray(t.memberDays.playerId, ids)).orderBy(desc(t.memberDays.day)).limit(1);
  const lastDay = latest?.day ? String(latest.day) : null;
  const recent = lastDay
    ? await db.select().from(t.memberDays).where(and(inArray(t.memberDays.playerId, ids), gte(t.memberDays.day, addDays(lastDay, -45))))
    : [];
  const byPlayer = new Map<number, typeof recent>();
  for (const d of recent) byPlayer.set(d.playerId, [...(byPlayer.get(d.playerId) ?? []), d]);
  return {
    lastDay,
    members: members.map((m) => {
      const days = (byPlayer.get(m.id) ?? []).sort((a, b) => String(b.day).localeCompare(String(a.day)));
      // The sheet isn't filled in every day, so use each member's last 7 days that have a construction number.
      const week = days.filter((d) => d.construction != null).slice(0, 7);
      const comp = days.find((d) => d.compPoints != null);
      return {
        ...m,
        construction7: week.reduce((s, d) => s + (d.construction ?? 0), 0),
        constructionDays: week.filter((d) => (d.construction ?? 0) > 0).length,
        compPoints: comp?.compPoints ?? null, compQuests: comp?.compQuests ?? null, compDay: comp ? String(comp.day) : null,
      };
    }).sort((a, b) => ROLE_ORDER.indexOf(a.role ?? "MEMB") - ROLE_ORDER.indexOf(b.role ?? "MEMB") || (b.contribution ?? 0) - (a.contribution ?? 0)),
  };
}

export async function formerMembers() {
  return db.select().from(t.players).where(eq(t.players.guildStatus, "gone")).orderBy(asc(t.players.server), asc(t.players.name));
}

/** Every week's top guilds, newest first, with our row picked out. */
export async function compHistory() {
  const rows = await db.select().from(t.compWeeks).orderBy(desc(t.compWeeks.week), asc(t.compWeeks.rank));
  const weeks = new Map<string, typeof rows>();
  for (const r of rows) weeks.set(String(r.week), [...(weeks.get(String(r.week)) ?? []), r]);
  return [...weeks.entries()].map(([week, list]) => ({ week, list, ours: list.find((r) => r.guild.toUpperCase() === GUILD_NAME.toUpperCase()) ?? null }));
}

/** One member's history: monthly totals and daily numbers. */
export async function memberHistory(playerId: number) {
  const [snapshots, days] = await Promise.all([
    db.select().from(t.memberSnapshots).where(eq(t.memberSnapshots.playerId, playerId)).orderBy(asc(t.memberSnapshots.day)),
    db.select().from(t.memberDays).where(eq(t.memberDays.playerId, playerId)).orderBy(asc(t.memberDays.day)),
  ]);
  // G-Comp points per week: the highest running total seen in each week (weeks end on Sunday).
  const weekly = new Map<string, { points: number; quests: number | null }>();
  for (const d of days) {
    if (d.compPoints == null) continue;
    const day = String(d.day);
    const dow = new Date(day + "T12:00:00Z").getUTCDay();
    const weekEnd = addDays(day, (7 - dow) % 7);
    const prev = weekly.get(weekEnd);
    if (!prev || d.compPoints > prev.points) weekly.set(weekEnd, { points: d.compPoints, quests: d.compQuests });
  }
  return { snapshots, days, weekly: [...weekly.entries()].sort().map(([week, v]) => ({ week, ...v })) };
}
