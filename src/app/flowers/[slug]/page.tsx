import Link from "next/link";
import { notFound } from "next/navigation";
import { and, eq } from "drizzle-orm";
import { db, t } from "@/db";
import { DELIVERY, getFlowerBySlug } from "@/lib/data";
import { getViewer } from "@/lib/session";
import { tierOf } from "@/lib/names";
import { wikiPageUrl } from "@/lib/wiki-parse";
import { FlowerImage } from "@/components/FlowerImage";
import { TierChip } from "@/components/TierChip";
import { createRequest, editFlower, toggleOwner } from "@/app/actions";

export async function generateMetadata({ params }: PageProps<"/flowers/[slug]">) {
  const f = await getFlowerBySlug((await params).slug).catch(() => null);
  return { title: f?.name ?? "Flower" };
}

export default async function FlowerPage({ params }: PageProps<"/flowers/[slug]">) {
  const { slug } = await params;
  const [f, viewer] = await Promise.all([getFlowerBySlug(slug), getViewer()]);
  if (!f) notFound();
  const member = !!viewer;
  const mine = !!viewer?.player && f.owners.some((o) => o.playerId === viewer.player!.id);
  const requests = member
    ? await db.select().from(t.requests).where(and(eq(t.requests.flowerId, f.id), eq(t.requests.status, "open")))
    : [];

  const facts: [string, string | number | null][] = [
    ["Rarity", f.rarity], ["Price", f.price], ["EXP", f.exp], ["Type", f.flowerType],
    ["Season", f.seasons.join(", ") || null], ["Light", f.light], ["Colour", f.color], ["Vase", f.vase],
    ["How to get it", f.source], ["Cultivation materials", f.materials],
  ];
  const byServer = new Map<number, typeof f.owners>();
  for (const o of f.owners) byServer.set(o.server, [...(byServer.get(o.server) ?? []), o]);

  return (
    <div className="space-y-5">
      <Link href="/" className="text-sm text-muted hover:text-parchment">← All flowers</Link>
      <div className="grid gap-5 md:grid-cols-[minmax(0,320px)_1fr]">
        <aside className="panel space-y-3 self-start">
          <h1 className="h1 text-xl leading-snug">{f.name}</h1>
          <FlowerImage src={f.imageUrl} alt={f.name} className="aspect-square w-full" />
          {f.description && <p className="text-sm italic text-parchment/85">“{f.description}”</p>}
          <dl className="divide-y divide-line text-sm">
            {member && (
              <div className="flex justify-between gap-3 py-1.5">
                <dt className="text-muted">G-Comp</dt>
                <dd><TierChip points={f.points} trackable={f.trackable} /> <span className="text-xs text-muted">{f.trackable ? tierOf(f.points).label : ""}</span></dd>
              </div>
            )}
            {facts.filter(([, v]) => v != null && v !== "").map(([k, v]) => (
              <div key={k} className="flex justify-between gap-3 py-1.5"><dt className="shrink-0 text-muted">{k}</dt><dd className="text-right">{v}</dd></div>
            ))}
          </dl>
          {f.aliases.length > 0 && <p className="text-xs text-muted">Also known as: {f.aliases.map((a) => a.name).join(", ")}</p>}
          {f.wikiTitle
            ? <a className="link text-sm" href={wikiPageUrl(f.wikiTitle)} target="_blank" rel="noreferrer">View on the wiki ↗</a>
            : <p className="text-xs text-muted">Not on the wiki yet.</p>}
          {viewer?.isAdmin && (
            <form action={editFlower} className="space-y-2 border-t border-line pt-3">
              <input type="hidden" name="id" value={f.id} />
              <span className="label">Admin: G-Comp points</span>
              <div className="flex gap-2">
                <select name="points" defaultValue={f.points ?? ""} className="field py-1">
                  <option value="">Unknown</option>
                  {[30, 28, 25, 23, 21, 14].map((p) => <option key={p} value={p}>{p}</option>)}
                </select>
                <label className="flex items-center gap-1 text-sm"><input type="checkbox" name="trackable" value="1" defaultChecked={f.trackable} /> tracked</label>
                <button className="btn-ghost">Save</button>
              </div>
            </form>
          )}
        </aside>

        <section className="space-y-5">
          <div className="panel space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="h2">Owners ({f.owners.length})</h2>
              {viewer?.player && (
                <form action={toggleOwner}>
                  <input type="hidden" name="flowerId" value={f.id} />
                  <input type="hidden" name="own" value={mine ? "0" : "1"} />
                  <button className={mine ? "btn-ghost" : "btn"}>{mine ? "✓ I own this (remove)" : "＋ I own this"}</button>
                </form>
              )}
              {viewer && !viewer.player && <Link href="/me" className="btn-ghost">Link your in-game name to mark flowers</Link>}
            </div>
            {f.owners.length === 0 ? <p className="text-sm text-muted">Nobody has this flower yet.</p> : (
              <div className="grid gap-3 sm:grid-cols-2">
                {[...byServer.entries()].map(([server, owners]) => (
                  <div key={server}>
                    <div className="label">Server {server}</div>
                    <ul className="flex flex-wrap gap-1.5">
                      {owners.map((o) => (
                        <li key={o.playerId}>
                          {member
                            ? <Link href={`/players/${o.playerId}`} className={`chip hover:border-accent ${o.isMember ? "border-gold/60" : ""}`}>{o.name}</Link>
                            : <span className="chip">{o.name}</span>}
                        </li>
                      ))}
                    </ul>
                  </div>
                ))}
              </div>
            )}
            {member && <p className="text-xs text-muted">Gold outline = in our Discord.</p>}
          </div>

          {member && (
            <div className="panel space-y-3">
              <h2 className="h2">Requests</h2>
              {requests.length > 0 && (
                <ul className="space-y-1 text-sm">
                  {requests.map((r) => <li key={r.id}>🙋 {r.requesterName} wants <b>{r.quantity}</b> · {DELIVERY[r.delivery]}{r.note ? ` · ${r.note}` : ""}</li>)}
                </ul>
              )}
              <form action={createRequest} className="flex flex-wrap items-end gap-2">
                <input type="hidden" name="flowerId" value={f.id} />
                <label><span className="label">How many</span><input name="quantity" type="number" min={1} max={1000} defaultValue={1} className="field w-24 py-1.5" required /></label>
                <label><span className="label">Where</span>
                  <select name="delivery" className="field py-1.5" defaultValue="either">
                    <option value="fields">Fields</option><option value="stalls">Stalls</option><option value="either">Either</option>
                  </select>
                </label>
                <label className="min-w-40 flex-1"><span className="label">Note (optional)</span><input name="note" maxLength={200} className="field py-1.5" /></label>
                <button className="btn">Request this flower</button>
              </form>
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
