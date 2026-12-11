import "server-only";
import { and, eq, inArray } from "drizzle-orm";
import { db, t } from "@/db";
import type { ParsedFlower } from "@/db/schema";
import { canonicalKey, displayName, normalizePlayer, slugify } from "./names";

/**
 * Excel import. Upload -> preview (nothing changes) -> the admin picks:
 *  - merge:   add new flowers and owners, fill in points that are missing; never removes anything.
 *  - replace: the file is the truth for owners and points: owners not in the file are removed.
 *             Flowers themselves are never deleted (they come from the wiki).
 */

export type ImportMode = "merge" | "replace";

export type ImportPlan = {
  mode: ImportMode;
  flowersInFile: number;
  newFlowers: string[]; // names in the file that match no flower yet (they'll be added, marked "not on wiki")
  pointChanges: { name: string; from: number | null; to: number | null }[];
  pointConflicts: { name: string; current: number | null; file: number | null }[]; // merge keeps current
  ownersAdded: number;
  ownersRemoved: number;
  newPlayers: number;
};

type Merged = { key: string; name: string; points: number | null; trackable: boolean; owners: Map<string, [number, string]> };

/** One entry per flower (the sheet can list a flower twice); owners deduplicated by server + name. */
function mergeParsed(parsed: ParsedFlower[]): Merged[] {
  const out = new Map<string, Merged>();
  for (const p of parsed) {
    const key = canonicalKey(p.name);
    if (!key) continue;
    let m = out.get(key);
    if (!m) out.set(key, (m = { key, name: displayName(p.name), points: p.points, trackable: p.trackable, owners: new Map() }));
    if (m.points == null || (p.points != null && p.points > m.points)) m.points = p.points ?? m.points;
    if (p.trackable) m.trackable = true;
    for (const [server, name] of p.owners) m.owners.set(`${server}|${normalizePlayer(name)}`, [server, name.trim()]);
  }
  return [...out.values()];
}

async function loadState() {
  const flowers = await db.select({ id: t.flowers.id, name: t.flowers.name, points: t.flowers.points, trackable: t.flowers.trackable }).from(t.flowers);
  const aliases = await db.select({ key: t.flowerAliases.key, flowerId: t.flowerAliases.flowerId }).from(t.flowerAliases);
  const players = await db.select({ id: t.players.id, name: t.players.name, server: t.players.server }).from(t.players);
  const owners = await db.select({ flowerId: t.flowerOwners.flowerId, playerId: t.flowerOwners.playerId }).from(t.flowerOwners);
  const byKey = new Map<string, number>();
  for (const f of flowers) byKey.set(canonicalKey(f.name), f.id);
  for (const a of aliases) if (!byKey.has(a.key)) byKey.set(a.key, a.flowerId);
  const playerKey = new Map(players.map((p) => [`${p.server}|${normalizePlayer(p.name)}`, p.id]));
  const ownerSet = new Set(owners.map((o) => `${o.flowerId}|${o.playerId}`));
  return { flowers: new Map(flowers.map((f) => [f.id, f])), byKey, playerKey, ownerSet };
}

export async function planImport(parsed: ParsedFlower[], mode: ImportMode): Promise<ImportPlan> {
  const merged = mergeParsed(parsed);
  const s = await loadState();
  const plan: ImportPlan = { mode, flowersInFile: merged.length, newFlowers: [], pointChanges: [], pointConflicts: [], ownersAdded: 0, ownersRemoved: 0, newPlayers: 0 };
  const keep = new Set<string>();
  const newPlayers = new Set<string>();
  for (const m of merged) {
    const id = s.byKey.get(m.key);
    const f = id != null ? s.flowers.get(id) : undefined;
    if (!f) plan.newFlowers.push(m.name);
    else if (m.points !== f.points) {
      if (mode === "replace" || f.points == null) plan.pointChanges.push({ name: f.name, from: f.points, to: m.points });
      else if (m.points != null) plan.pointConflicts.push({ name: f.name, current: f.points, file: m.points });
    }
    for (const [pk] of m.owners) {
      const pid = s.playerKey.get(pk);
      if (pid == null) { newPlayers.add(pk); plan.ownersAdded++; continue; }
      if (f) keep.add(`${f.id}|${pid}`);
      if (!f || !s.ownerSet.has(`${f.id}|${pid}`)) plan.ownersAdded++;
    }
  }
  plan.newPlayers = newPlayers.size;
  if (mode === "replace") plan.ownersRemoved = [...s.ownerSet].filter((k) => !keep.has(k)).length;
  return plan;
}

export async function applyImport(parsed: ParsedFlower[], mode: ImportMode) {
  const merged = mergeParsed(parsed);
  const s = await loadState();
  const now = new Date();
  const taken = new Set((await db.select({ slug: t.flowers.slug }).from(t.flowers)).map((r) => r.slug));
  const slugFor = (name: string) => {
    const base = slugify(name);
    let slug = base;
    for (let n = 2; taken.has(slug); n++) slug = `${base}-${n}`;
    taken.add(slug);
    return slug;
  };

  // 1. Flowers: create the ones we don't have, update points/trackable.
  for (const m of merged) {
    let id = s.byKey.get(m.key);
    if (id == null) {
      const [row] = await db.insert(t.flowers).values({ name: m.name, slug: slugFor(m.name), points: m.points, trackable: m.trackable }).returning({ id: t.flowers.id });
      id = row.id;
      s.byKey.set(m.key, id);
      s.flowers.set(id, { id, name: m.name, points: m.points, trackable: m.trackable });
    } else {
      const f = s.flowers.get(id)!;
      const points = mode === "replace" ? m.points : f.points ?? m.points;
      const trackable = mode === "replace" ? m.trackable : f.trackable || m.trackable;
      if (points !== f.points || trackable !== f.trackable) {
        await db.update(t.flowers).set({ points, trackable, updatedAt: now }).where(eq(t.flowers.id, id));
      }
    }
    // Remember the sheet's spelling so scans and searches with it still find the flower.
    await db.insert(t.flowerAliases).values({ key: m.key, name: m.name, flowerId: id, source: "sheet" }).onConflictDoNothing();
  }

  // 2. Players: create missing ones (server + in-game name).
  const wanted = new Map<string, [number, string]>();
  for (const m of merged) for (const [pk, v] of m.owners) if (!s.playerKey.has(pk)) wanted.set(pk, v);
  const newOnes = [...wanted.entries()];
  for (let i = 0; i < newOnes.length; i += 200) {
    const rows = await db.insert(t.players).values(newOnes.slice(i, i + 200).map(([, [server, name]]) => ({ server, name })))
      .onConflictDoNothing().returning({ id: t.players.id, name: t.players.name, server: t.players.server });
    for (const r of rows) s.playerKey.set(`${r.server}|${normalizePlayer(r.name)}`, r.id);
  }
  // Names that clashed on (server, lower(name)) are already there under a slightly different spelling.
  if (newOnes.some(([pk]) => !s.playerKey.has(pk))) {
    const all = await db.select({ id: t.players.id, name: t.players.name, server: t.players.server }).from(t.players);
    for (const p of all) s.playerKey.set(`${p.server}|${normalizePlayer(p.name)}`, p.id);
  }

  // 3. Owners.
  const fileOwners: { flowerId: number; playerId: number }[] = [];
  for (const m of merged) {
    const flowerId = s.byKey.get(m.key)!;
    for (const [pk] of m.owners) {
      const playerId = s.playerKey.get(pk);
      if (playerId != null) fileOwners.push({ flowerId, playerId });
    }
  }
  let removed = 0;
  if (mode === "replace") {
    const keep = new Set(fileOwners.map((o) => `${o.flowerId}|${o.playerId}`));
    const drop = [...s.ownerSet].filter((k) => !keep.has(k)).map((k) => k.split("|").map(Number) as [number, number]);
    const byFlower = new Map<number, number[]>();
    for (const [f, p] of drop) byFlower.set(f, [...(byFlower.get(f) ?? []), p]);
    for (const [flowerId, playerIds] of byFlower) {
      await db.delete(t.flowerOwners).where(and(eq(t.flowerOwners.flowerId, flowerId), inArray(t.flowerOwners.playerId, playerIds)));
      removed += playerIds.length;
    }
  }
  const toAdd = fileOwners.filter((o) => !s.ownerSet.has(`${o.flowerId}|${o.playerId}`));
  for (let i = 0; i < toAdd.length; i += 500) {
    await db.insert(t.flowerOwners).values(toAdd.slice(i, i + 500).map((o) => ({ ...o, source: "sheet" }))).onConflictDoNothing();
  }
  return { flowers: merged.length, ownersAdded: toAdd.length, ownersRemoved: removed, newPlayers: newOnes.length };
}
