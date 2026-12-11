import "server-only";
import { and, eq, inArray, notInArray, sql } from "drizzle-orm";
import { db, t } from "@/db";
import type { GuildData, SheetPlayer } from "@/db/schema";
import { normalizePlayer } from "./names";

/**
 * Saves the guild part of a workbook. Always safe to repeat: every row is keyed by player + day
 * (or week + guild), so uploading the same sheet twice changes nothing, and a newer sheet adds to it.
 *  - the CONTRIBUTION roster becomes the current guild (role, level, contribution);
 *    people who were on the roster before but aren't now are marked as gone, as is everyone on GONE.
 */
export type GuildPlan = { members: number; newPlayers: number; days: number; snapshots: number; weeks: number; gone: number; firstDay: string | null; lastDay: string | null };

const key = (p: SheetPlayer) => `${p.server}|${normalizePlayer(p.name)}`;

export function summarizeGuild(data: GuildData, known?: Set<string>): GuildPlan {
  const people = new Set([...data.roster, ...data.snapshots, ...data.days, ...data.gone].map(key));
  const days = data.days.map((d) => d.day).sort();
  return {
    members: data.roster.length, newPlayers: known ? [...people].filter((k) => !known.has(k)).length : 0,
    days: data.days.length, snapshots: data.snapshots.length, weeks: new Set(data.weeks.map((w) => w.week)).size,
    gone: data.gone.length, firstDay: days[0] ?? null, lastDay: days.at(-1) ?? null,
  };
}

export async function planGuild(data: GuildData) {
  const players = await db.select({ name: t.players.name, server: t.players.server }).from(t.players);
  return summarizeGuild(data, new Set(players.map(key)));
}

export async function applyGuild(data: GuildData) {
  // 1. every player mentioned anywhere
  const all = await db.select({ id: t.players.id, name: t.players.name, server: t.players.server }).from(t.players);
  const ids = new Map(all.map((p) => [key(p), p.id]));
  const wanted = new Map<string, SheetPlayer>();
  for (const p of [...data.roster, ...data.snapshots, ...data.days, ...data.gone]) if (!ids.has(key(p))) wanted.set(key(p), p);
  const newOnes = [...wanted.values()];
  for (let i = 0; i < newOnes.length; i += 200) {
    const rows = await db.insert(t.players).values(newOnes.slice(i, i + 200).map((p) => ({ server: p.server, name: p.name })))
      .onConflictDoNothing().returning({ id: t.players.id, name: t.players.name, server: t.players.server });
    for (const r of rows) ids.set(key(r), r.id);
  }
  if (newOnes.some((p) => !ids.has(key(p)))) {
    for (const p of await db.select({ id: t.players.id, name: t.players.name, server: t.players.server }).from(t.players)) ids.set(key(p), p.id);
  }
  const idOf = (p: SheetPlayer) => ids.get(key(p))!;

  // 2. the current roster
  if (data.roster.length) {
    const rosterIds = data.roster.map(idOf);
    for (const m of data.roster) {
      await db.update(t.players).set({
        guildStatus: "member", role: m.role, level: m.level, contribution: m.contribution,
        statsDay: data.rosterDay, updatedAt: new Date(),
      }).where(eq(t.players.id, idOf(m)));
    }
    await db.update(t.players).set({ guildStatus: "gone" })
      .where(and(eq(t.players.guildStatus, "member"), notInArray(t.players.id, rosterIds)));
  }
  const goneIds = data.gone.map(idOf).filter((id) => !data.roster.some((m) => idOf(m) === id));
  if (goneIds.length) await db.update(t.players).set({ guildStatus: "gone" }).where(inArray(t.players.id, goneIds));

  // 3. history: snapshots and daily numbers (newest upload wins for the same day)
  const snaps = new Map<string, typeof t.memberSnapshots.$inferInsert>();
  for (const s of data.snapshots) snaps.set(`${idOf(s)}|${s.day}`, { playerId: idOf(s), day: s.day, contribution: s.contribution, level: s.level, role: s.role });
  const snapRows = [...snaps.values()];
  for (let i = 0; i < snapRows.length; i += 300) {
    await db.insert(t.memberSnapshots).values(snapRows.slice(i, i + 300)).onConflictDoUpdate({
      target: [t.memberSnapshots.playerId, t.memberSnapshots.day],
      set: { contribution: sqlExcluded("contribution"), level: sqlExcluded("level"), role: sqlExcluded("role") },
    });
  }
  const days = new Map<string, typeof t.memberDays.$inferInsert>();
  for (const d of data.days) days.set(`${idOf(d)}|${d.day}`, { playerId: idOf(d), day: d.day, construction: d.construction, compQuests: d.compQuests, compPoints: d.compPoints });
  const dayRows = [...days.values()];
  for (let i = 0; i < dayRows.length; i += 500) {
    await db.insert(t.memberDays).values(dayRows.slice(i, i + 500)).onConflictDoUpdate({
      target: [t.memberDays.playerId, t.memberDays.day],
      set: { construction: sqlExcluded("construction"), compQuests: sqlExcluded("comp_quests"), compPoints: sqlExcluded("comp_points") },
    });
  }

  // 4. weekly G-Comp results
  const weeks = new Map<string, typeof t.compWeeks.$inferInsert>();
  for (const w of data.weeks) weeks.set(`${w.week}|${w.guild}`, w);
  const weekRows = [...weeks.values()];
  if (weekRows.length) {
    await db.insert(t.compWeeks).values(weekRows).onConflictDoUpdate({
      target: [t.compWeeks.week, t.compWeeks.guild],
      set: { rank: sqlExcluded("rank"), guildCode: sqlExcluded("guild_code"), level: sqlExcluded("level"), members: sqlExcluded("members"), points: sqlExcluded("points"), avgPoints: sqlExcluded("avg_points") },
    });
  }
  return summarizeGuild(data);
}

const sqlExcluded = (col: string) => sql.raw(`excluded."${col}"`);
