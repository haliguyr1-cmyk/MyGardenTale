import "server-only";
import { asc, eq, isNotNull } from "drizzle-orm";
import { db, t } from "@/db";
import { listFlowers } from "./data";
import { buildWorkbook } from "./excel";

/** The whole database as the guild sheet's layout, using the sheet's own flower spellings where known. */
export async function exportWorkbook() {
  const [flowers, aliases, members, weeks] = await Promise.all([
    listFlowers(),
    db.select({ flowerId: t.flowerAliases.flowerId, name: t.flowerAliases.name }).from(t.flowerAliases).where(eq(t.flowerAliases.source, "sheet")),
    db.select().from(t.players).where(eq(t.players.guildStatus, "member")).orderBy(asc(t.players.name)),
    db.select().from(t.compWeeks).where(isNotNull(t.compWeeks.week)),
  ]);
  const sheetName = new Map<number, string>();
  for (const a of aliases) if (a.name.includes(",")) sheetName.set(a.flowerId, a.name);
  return buildWorkbook(
    flowers.map((f) => ({
      name: sheetName.get(f.id) ?? f.name, points: f.points, trackable: f.trackable, rarity: f.rarity,
      owners: f.owners.map((o) => ({ server: o.server, name: o.name })),
    })),
    {
      members: members.map((m) => ({ role: m.role, contribution: m.contribution, server: m.server, name: m.name, level: m.level })),
      weeks: weeks.map((w) => ({ ...w, week: String(w.week) })),
    },
  );
}
