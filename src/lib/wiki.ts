import "server-only";
import { eq, isNotNull } from "drizzle-orm";
import { db, t } from "@/db";
import { canonicalKey, slugify } from "./names";
import { flowerListTitles, parseFlowerPage, WIKI_API, type WikiFlower } from "./wiki-parse";
import { setSetting } from "./settings";

/**
 * Daily sync from the My Garden Tale wiki (Vercel cron, the Admin page button, or /flower_wiki_sync).
 * The wiki decides flower names and pictures. A renamed page (old name now a redirect) renames the
 * flower here and keeps the old name as an alias, so owners, requests and old spellings all follow.
 * Nothing is ever deleted, and if the wiki looks wrong (unreachable, far fewer flowers than before)
 * the sync stops before changing anything.
 */

const UA = "MGTGuildSite/1.0 (Discord guild website; daily flower sync)";
const LIST_PAGE = "Flowers";
const BATCH = 50;

export class WikiError extends Error {}

async function api(params: Record<string, string>) {
  const url = new URL(WIKI_API);
  for (const [k, v] of Object.entries({ format: "json", formatversion: "2", ...params })) url.searchParams.set(k, v);
  const res = await fetch(url, { headers: { "User-Agent": UA }, cache: "no-store", signal: AbortSignal.timeout(25_000) });
  if (!res.ok) throw new WikiError(`The wiki answered ${res.status} ${res.statusText}`);
  const body = await res.json() as Record<string, unknown> & { error?: { info?: string } };
  if (body.error) throw new WikiError(`Wiki error: ${body.error.info ?? "unknown"}`);
  return body;
}

type Page = { title: string; missing?: boolean; revisions?: { slots?: { main?: { content?: string } }; content?: string }[]; original?: { source: string } };

/** Reads every flower on the wiki: [flowers, redirects old name -> current title]. */
export async function fetchWikiFlowers() {
  const list = await api({ action: "parse", page: LIST_PAGE, prop: "links", redirects: "1" }) as { parse?: { links?: { ns: number; title: string; exists?: boolean }[] } };
  const titles = flowerListTitles(list.parse?.links ?? []);
  if (titles.length < 20) throw new WikiError(`The wiki's "${LIST_PAGE}" page only lists ${titles.length} links; it may have changed. Nothing was changed.`);

  const flowers = new Map<string, WikiFlower & { imageUrl: string | null }>();
  const redirects = new Map<string, string>();
  for (let i = 0; i < titles.length; i += BATCH) {
    const q = await api({
      action: "query", titles: titles.slice(i, i + BATCH).join("|"), redirects: "1",
      prop: "revisions|pageimages", rvprop: "content", rvslots: "main", piprop: "original",
    }) as { query?: { pages?: Page[]; redirects?: { from: string; to: string }[] } };
    for (const r of q.query?.redirects ?? []) redirects.set(r.from, r.to);
    for (const p of q.query?.pages ?? []) {
      if (p.missing) continue;
      const text = p.revisions?.[0]?.slots?.main?.content ?? p.revisions?.[0]?.content ?? "";
      const f = parseFlowerPage(p.title, text);
      if (f) flowers.set(p.title, { ...f, imageUrl: p.original?.source ?? null });
    }
  }

  // Pictures the page-image lookup missed: ask for the infobox file's URL directly.
  const needs = [...flowers.values()].filter((f) => !f.imageUrl && f.image);
  for (let i = 0; i < needs.length; i += BATCH) {
    const batch = needs.slice(i, i + BATCH);
    const q = await api({ action: "query", titles: batch.map((f) => `File:${f.image}`).join("|"), prop: "imageinfo", iiprop: "url" }) as
      { query?: { pages?: { title: string; imageinfo?: { url: string }[] }[]; normalized?: { from: string; to: string }[] } };
    const norm = new Map((q.query?.normalized ?? []).map((n) => [n.from, n.to]));
    const urls = new Map((q.query?.pages ?? []).map((p) => [p.title, p.imageinfo?.[0]?.url ?? null]));
    for (const f of batch) {
      const key = `File:${f.image}`;
      f.imageUrl = urls.get(norm.get(key) ?? key) ?? null;
    }
  }
  return { flowers: [...flowers.values()], redirects };
}

async function uniqueSlug(name: string, takenBy?: number) {
  const base = slugify(name);
  for (let n = 1; ; n++) {
    const slug = n === 1 ? base : `${base}-${n}`;
    const [row] = await db.select({ id: t.flowers.id }).from(t.flowers).where(eq(t.flowers.slug, slug));
    if (!row || row.id === takenBy) return slug;
  }
}

async function addAlias(name: string, flowerId: number, source: string) {
  const key = canonicalKey(name);
  if (!key) return;
  await db.insert(t.flowerAliases).values({ key, name, flowerId, source })
    .onConflictDoUpdate({ target: t.flowerAliases.key, set: { flowerId, name, source } });
}

export type WikiSyncResult = { ok: boolean; at: string; onWiki: number; added: string[]; renamed: [string, string][]; updated: number; notOnWiki: number; error?: string };

export async function syncFromWiki(opts: { dryRun?: boolean } = {}): Promise<WikiSyncResult> {
  const at = new Date().toISOString();
  let data: Awaited<ReturnType<typeof fetchWikiFlowers>>;
  try {
    data = await fetchWikiFlowers();
  } catch (e) {
    const r: WikiSyncResult = { ok: false, at, onWiki: 0, added: [], renamed: [], updated: 0, notOnWiki: 0, error: e instanceof Error ? e.message : String(e) };
    if (!opts.dryRun) await setSetting("wikiSync", r);
    return r;
  }

  const existing = await db.select().from(t.flowers);
  const linked = existing.filter((f) => f.wikiTitle);
  if (data.flowers.length < Math.max(20, linked.length * 0.6)) {
    const r: WikiSyncResult = {
      ok: false, at, onWiki: data.flowers.length, added: [], renamed: [], updated: 0, notOnWiki: 0,
      error: `Only ${data.flowers.length} flower pages read from the wiki (we already know ${linked.length}). Nothing was changed; the wiki may be down or redesigned.`,
    };
    if (!opts.dryRun) await setSetting("wikiSync", r);
    return r;
  }

  const byTitle = new Map(linked.map((f) => [f.wikiTitle!, f]));
  const aliases = new Map((await db.select().from(t.flowerAliases)).map((a) => [a.key, a.flowerId]));
  const byKey = new Map(existing.filter((f) => !f.wikiTitle).map((f) => [canonicalKey(f.name), f]));
  const byId = new Map(existing.map((f) => [f.id, f]));
  // Old title -> current title, for every redirect we saw.
  const oldNames = new Map<string, string[]>();
  for (const [from, to] of data.redirects) oldNames.set(to, [...(oldNames.get(to) ?? []), from]);

  const result: WikiSyncResult = { ok: true, at, onWiki: data.flowers.length, added: [], renamed: [], updated: 0, notOnWiki: 0 };
  const seen = new Set<number>();

  for (const w of data.flowers) {
    const olds = oldNames.get(w.title) ?? [];
    // Find the flower this page is: same wiki title, a page it was renamed from, or a matching name/alias.
    let f = byTitle.get(w.title) ?? olds.map((o) => byTitle.get(o)).find(Boolean);
    if (!f) {
      for (const n of [w.title, ...olds]) {
        const k = canonicalKey(n);
        const viaAlias = aliases.get(k);
        f = byKey.get(k) ?? (viaAlias != null ? byId.get(viaAlias) : undefined);
        if (f && (!f.wikiTitle || f.wikiTitle === w.title)) break;
        f = undefined;
      }
    }
    const facts = {
      name: w.title, wikiTitle: w.title, imageUrl: w.imageUrl, description: w.description, price: w.price, exp: w.exp,
      rarity: w.rarity, flowerType: w.flowerType, seasons: w.seasons, light: w.light, color: w.color, source: w.source,
      vase: w.vase, materials: w.materials, wiki: w.fields, wikiSyncedAt: new Date(at), updatedAt: new Date(at),
    };
    if (opts.dryRun) {
      if (!f) result.added.push(w.title);
      else if (f.name !== w.title) result.renamed.push([f.name, w.title]);
      else result.updated++;
      continue;
    }
    if (f) {
      seen.add(f.id);
      if (f.name !== w.title) {
        result.renamed.push([f.name, w.title]);
        await addAlias(f.name, f.id, f.wikiTitle ? "wiki-redirect" : "sheet");
      }
      await db.update(t.flowers).set({ ...facts, slug: await uniqueSlug(w.title, f.id) }).where(eq(t.flowers.id, f.id));
      result.updated++;
      for (const o of olds) await addAlias(o, f.id, "wiki-redirect");
    } else {
      const [row] = await db.insert(t.flowers).values({ ...facts, slug: await uniqueSlug(w.title) }).returning({ id: t.flowers.id });
      seen.add(row.id);
      result.added.push(w.title);
      for (const o of olds) await addAlias(o, row.id, "wiki-redirect");
    }
  }
  result.notOnWiki = existing.filter((f) => !seen.has(f.id)).length;
  if (!opts.dryRun) await setSetting("wikiSync", result);
  return result;
}

/** Flowers we have that the wiki doesn't (sheet-only names): shown on the Admin page to fix by hand. */
export async function flowersNotOnWiki() {
  const all = await db.select({ id: t.flowers.id, name: t.flowers.name, slug: t.flowers.slug, wikiTitle: t.flowers.wikiTitle }).from(t.flowers);
  return all.filter((f) => !f.wikiTitle);
}

export const hasWikiData = async () => (await db.select({ id: t.flowers.id }).from(t.flowers).where(isNotNull(t.flowers.wikiTitle)).limit(1)).length > 0;
