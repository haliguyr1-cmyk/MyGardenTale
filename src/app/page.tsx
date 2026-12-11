import Link from "next/link";
import { db, t } from "@/db";
import { listFlowers } from "@/lib/data";
import { getViewer } from "@/lib/session";
import { getSetting } from "@/lib/settings";
import { FlowerBrowser, type BrowserFlower } from "@/components/FlowerBrowser";
import type { WikiSyncResult } from "@/lib/wiki";

export const metadata = { title: "Flowers" };

/** Every flower in the game and who owns it. Public; G-Comp points only for logged-in members. */
export default async function FlowersPage() {
  const [viewer, flowers, aliases, sync] = await Promise.all([
    getViewer(),
    listFlowers().catch(() => null),
    db.select({ flowerId: t.flowerAliases.flowerId, name: t.flowerAliases.name }).from(t.flowerAliases).catch(() => []),
    getSetting<WikiSyncResult>("wikiSync"),
  ]);
  const members = !!viewer;
  if (!flowers) {
    return <div className="panel">The database isn&apos;t set up yet. See the README&apos;s setup steps.</div>;
  }
  const aliasMap = new Map<number, string[]>();
  for (const a of aliases) aliasMap.set(a.flowerId, [...(aliasMap.get(a.flowerId) ?? []), a.name]);
  const list: BrowserFlower[] = flowers.map((f) => ({
    slug: f.slug, name: f.name, imageUrl: f.imageUrl,
    points: members ? f.points : null, trackable: members ? f.trackable : true,
    rarity: f.rarity, seasons: f.seasons, color: f.color, flowerType: f.flowerType,
    owners: f.owners.map((o) => `S${o.server}.${o.name}`), aliases: aliasMap.get(f.id) ?? [],
  }));
  const owned = flowers.filter((f) => f.owners.length).length;

  return (
    <div className="space-y-5">
      <section className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="h1">Flower Collection</h1>
          <p className="text-sm text-muted">
            {flowers.length} flowers · {owned} with owners
            {sync?.ok && <> · wiki synced {new Date(sync.at).toLocaleDateString("en-CA")}</>}
          </p>
        </div>
        {!viewer && <p className="max-w-sm text-right text-xs text-muted">Guild members: log in with Discord for requests, codes, G-Comp and to update your own flowers.</p>}
        {viewer && !viewer.player && <Link href="/me" className="btn-gold">Link your in-game name</Link>}
      </section>
      {flowers.length ? <FlowerBrowser flowers={list} members={members} /> : (
        <div className="panel text-sm">No flowers yet. An admin can run the wiki sync and import the flower sheet from the Admin page.</div>
      )}
    </div>
  );
}
