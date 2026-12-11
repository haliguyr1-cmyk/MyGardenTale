import "server-only";
import { and, asc, eq, inArray } from "drizzle-orm";
import { db, t } from "@/db";

/** How many gallery screenshots a member can have waiting or in review at once. */
export const MAX_ACTIVE_UPLOADS = 50;

export type ReviewItem = { flowerId: number; name: string; imageUrl: string | null; points: number | null; sure: boolean; read: string | null };

/** A member's uploads and, once the bot has read them, what they add to their collection. */
export async function myUploads(playerId: number) {
  const rows = await db.select({ id: t.uploads.id, status: t.uploads.status, result: t.uploads.result, error: t.uploads.error, createdAt: t.uploads.createdAt })
    .from(t.uploads).where(and(eq(t.uploads.playerId, playerId), inArray(t.uploads.status, ["pending", "reading", "done", "failed"])))
    .orderBy(asc(t.uploads.createdAt));
  const count = (s: string) => rows.filter((r) => r.status === s).length;
  const owned = new Set((await db.select({ id: t.flowerOwners.flowerId }).from(t.flowerOwners).where(eq(t.flowerOwners.playerId, playerId))).map((r) => r.id));
  const cards = rows.filter((r) => r.status === "done").flatMap((r) => r.result?.cards ?? []);
  const ids = [...new Set(cards.filter((c) => c.flowerId != null).map((c) => c.flowerId!))];
  const flowers = ids.length
    ? await db.select({ id: t.flowers.id, name: t.flowers.name, imageUrl: t.flowers.imageUrl, points: t.flowers.points }).from(t.flowers).where(inArray(t.flowers.id, ids))
    : [];
  const byId = new Map(flowers.map((f) => [f.id, f]));
  const fresh = new Map<number, ReviewItem>();
  let already = 0;
  const notGrown: string[] = [];
  const unknown = new Set<string>();
  for (const c of cards) {
    if (c.state === "not_cultivated") { notGrown.push(c.name ?? c.raw ?? "?"); continue; }
    if (c.flowerId == null || !byId.has(c.flowerId)) { if (c.raw) unknown.add(c.raw); continue; }
    if (owned.has(c.flowerId)) { already++; continue; }
    const f = byId.get(c.flowerId)!;
    const prev = fresh.get(f.id);
    const sure = c.score >= 0.8;
    if (!prev || (sure && !prev.sure)) fresh.set(f.id, { flowerId: f.id, name: f.name, imageUrl: f.imageUrl, points: f.points, sure, read: sure ? null : c.raw });
  }
  return {
    total: rows.length, waiting: count("pending") + count("reading"), failed: rows.filter((r) => r.status === "failed"),
    done: count("done"), fresh: [...fresh.values()].sort((a, b) => Number(b.sure) - Number(a.sure) || a.name.localeCompare(b.name)),
    already, notGrown, unknown: [...unknown],
  };
}
