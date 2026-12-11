import "server-only";
import { and, asc, desc, eq, gt, isNull, or } from "drizzle-orm";
import { db, t } from "@/db";
import { canonicalKey, normalizePlayer } from "./names";

export type Owner = { playerId: number; server: number; name: string; discordName: string | null; isMember: boolean };

async function ownersByFlower() {
  const rows = await db.select({
    flowerId: t.flowerOwners.flowerId, playerId: t.players.id, server: t.players.server, name: t.players.name,
    discordName: t.players.discordName, isMember: t.players.isMember,
  }).from(t.flowerOwners).innerJoin(t.players, eq(t.players.id, t.flowerOwners.playerId))
    .orderBy(asc(t.players.server), asc(t.players.name));
  const map = new Map<number, Owner[]>();
  for (const { flowerId, ...o } of rows) map.set(flowerId, [...(map.get(flowerId) ?? []), o]);
  return map;
}

/** Every flower with its owners (fine for the game's ~700 flowers). */
export async function listFlowers() {
  const [flowers, owners] = await Promise.all([db.select().from(t.flowers).orderBy(asc(t.flowers.name)), ownersByFlower()]);
  return flowers.map((f) => ({ ...f, owners: owners.get(f.id) ?? [] }));
}
export type FlowerWithOwners = Awaited<ReturnType<typeof listFlowers>>[number];

export async function getFlowerBySlug(slug: string) {
  const [f] = await db.select().from(t.flowers).where(eq(t.flowers.slug, slug));
  if (!f) return null;
  const owners = (await ownersByFlower()).get(f.id) ?? [];
  const aliases = await db.select({ name: t.flowerAliases.name, source: t.flowerAliases.source }).from(t.flowerAliases).where(eq(t.flowerAliases.flowerId, f.id));
  return { ...f, owners, aliases: aliases.filter((a) => canonicalKey(a.name) !== canonicalKey(f.name)) };
}

/** Name, old name, sheet spelling, or a unique partial match. */
export async function findFlower(name: string) {
  const key = canonicalKey(name);
  if (!key) return null;
  const all = await db.select({ id: t.flowers.id, name: t.flowers.name }).from(t.flowers);
  const exact = all.find((f) => canonicalKey(f.name) === key);
  if (exact) return exact.id;
  const [alias] = await db.select({ flowerId: t.flowerAliases.flowerId }).from(t.flowerAliases).where(eq(t.flowerAliases.key, key));
  if (alias) return alias.flowerId;
  const words = key.split(" ");
  const partial = all.filter((f) => { const k = canonicalKey(f.name); return words.every((w) => k.includes(w)); });
  return partial.length === 1 ? partial[0].id : null;
}

export async function flowerById(id: number) {
  const [f] = await db.select().from(t.flowers).where(eq(t.flowers.id, id));
  if (!f) return null;
  return { ...f, owners: (await ownersByFlower()).get(id) ?? [] };
}

export async function listPlayers() {
  const players = await db.select().from(t.players).orderBy(asc(t.players.server), asc(t.players.name));
  const counts = await db.select({ playerId: t.flowerOwners.playerId, flowerId: t.flowerOwners.flowerId, points: t.flowers.points })
    .from(t.flowerOwners).innerJoin(t.flowers, eq(t.flowers.id, t.flowerOwners.flowerId));
  const agg = new Map<number, { flowers: number; points: number }>();
  for (const c of counts) {
    const a = agg.get(c.playerId) ?? { flowers: 0, points: 0 };
    a.flowers++; a.points += c.points ?? 0;
    agg.set(c.playerId, a);
  }
  return players.map((p) => ({ ...p, ...(agg.get(p.id) ?? { flowers: 0, points: 0 }) }));
}

export async function getPlayer(id: number) {
  const [p] = await db.select().from(t.players).where(eq(t.players.id, id));
  if (!p) return null;
  const flowers = await db.select({ id: t.flowers.id, slug: t.flowers.slug, name: t.flowers.name, imageUrl: t.flowers.imageUrl, points: t.flowers.points, rarity: t.flowers.rarity, source: t.flowerOwners.source })
    .from(t.flowerOwners).innerJoin(t.flowers, eq(t.flowers.id, t.flowerOwners.flowerId))
    .where(eq(t.flowerOwners.playerId, id)).orderBy(desc(t.flowers.points), asc(t.flowers.name));
  return { ...p, flowers };
}

export async function findPlayer(server: number, name: string) {
  const want = normalizePlayer(name);
  const rows = await db.select().from(t.players).where(eq(t.players.server, server));
  return rows.find((p) => normalizePlayer(p.name) === want) ?? null;
}

export async function getOrCreatePlayer(server: number, name: string) {
  const found = await findPlayer(server, name);
  if (found) return found;
  const [row] = await db.insert(t.players).values({ server, name: name.trim() }).onConflictDoNothing().returning();
  return row ?? (await findPlayer(server, name))!;
}

export async function setOwner(flowerId: number, playerId: number, own: boolean, source = "site") {
  if (own) await db.insert(t.flowerOwners).values({ flowerId, playerId, source }).onConflictDoNothing();
  else await db.delete(t.flowerOwners).where(and(eq(t.flowerOwners.flowerId, flowerId), eq(t.flowerOwners.playerId, playerId)));
}

export async function openRequests() {
  return db.select({
    id: t.requests.id, quantity: t.requests.quantity, delivery: t.requests.delivery, note: t.requests.note,
    requesterName: t.requests.requesterName, requesterDiscordId: t.requests.requesterDiscordId, createdAt: t.requests.createdAt,
    flowerId: t.flowers.id, flowerName: t.flowers.name, slug: t.flowers.slug, imageUrl: t.flowers.imageUrl, points: t.flowers.points,
  }).from(t.requests).innerJoin(t.flowers, eq(t.flowers.id, t.requests.flowerId))
    .where(eq(t.requests.status, "open")).orderBy(desc(t.requests.createdAt));
}

export async function activeCodes() {
  return db.select().from(t.codes).where(or(isNull(t.codes.expiresAt), gt(t.codes.expiresAt, new Date()))).orderBy(asc(t.codes.expiresAt));
}

/** Every name the bot should accept: current names plus aliases (old wiki names, sheet spellings). */
export async function nameCatalog() {
  const flowers = await db.select({ id: t.flowers.id, name: t.flowers.name, points: t.flowers.points, trackable: t.flowers.trackable, imageUrl: t.flowers.imageUrl }).from(t.flowers).orderBy(asc(t.flowers.name));
  const aliases = await db.select({ name: t.flowerAliases.name, flowerId: t.flowerAliases.flowerId }).from(t.flowerAliases);
  return { flowers, aliases };
}

export const DELIVERY: Record<string, string> = { fields: "🌾 Fields", stalls: "🏪 Stalls", either: "🌾🏪 Either" };
