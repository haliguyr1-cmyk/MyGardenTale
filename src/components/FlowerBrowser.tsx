"use client";
import Link from "next/link";
import { useMemo, useState } from "react";
import { FlowerImage } from "./FlowerImage";
import { TierChip } from "./TierChip";

export type BrowserFlower = {
  slug: string;
  name: string;
  imageUrl: string | null;
  points: number | null;
  trackable: boolean;
  rarity: string | null;
  seasons: string[];
  color: string | null;
  flowerType: string | null;
  owners: string[]; // "S12.Name"
  aliases: string[];
};

const uniq = (xs: (string | null | undefined)[]) => [...new Set(xs.filter(Boolean) as string[])].sort();

/** `members` = logged-in guild members: only they see G-Comp points (the server leaves points out otherwise). */
export function FlowerBrowser({ flowers, members }: { flowers: BrowserFlower[]; members: boolean }) {
  const [q, setQ] = useState("");
  const [tier, setTier] = useState("");
  const [rarity, setRarity] = useState("");
  const [season, setSeason] = useState("");
  const [color, setColor] = useState("");
  const [owned, setOwned] = useState("");
  const [sort, setSort] = useState("name");
  const [limit, setLimit] = useState(120);

  const options = useMemo(() => ({
    rarities: uniq(flowers.map((f) => f.rarity)),
    seasons: uniq(flowers.flatMap((f) => f.seasons)),
    colors: uniq(flowers.flatMap((f) => (f.color ?? "").split(/,\s*/))),
  }), [flowers]);

  const shown = useMemo(() => {
    const needle = q.trim().toLowerCase();
    const list = flowers.filter((f) =>
      (!needle || f.name.toLowerCase().includes(needle) || f.aliases.some((a) => a.toLowerCase().includes(needle))
        || f.owners.some((o) => o.toLowerCase().includes(needle)))
      && (!tier || (tier === "unknown" ? f.trackable && f.points == null : tier === "greens" ? !f.trackable : String(f.points) === tier))
      && (!rarity || f.rarity === rarity)
      && (!season || f.seasons.includes(season))
      && (!color || (f.color ?? "").split(/,\s*/).includes(color))
      && (!owned || (owned === "yes" ? f.owners.length > 0 : f.owners.length === 0)));
    if (sort === "points") list.sort((a, b) => (b.points ?? -1) - (a.points ?? -1) || a.name.localeCompare(b.name));
    if (sort === "owners") list.sort((a, b) => b.owners.length - a.owners.length || a.name.localeCompare(b.name));
    return list;
  }, [flowers, q, tier, rarity, season, color, owned, sort]);

  const select = (value: string, set: (v: string) => void, label: string, opts: [string, string][]) => (
    <label className="min-w-0">
      <span className="label">{label}</span>
      <select className="field py-1.5" value={value} onChange={(e) => { set(e.target.value); setLimit(120); }}>
        {opts.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
      </select>
    </label>
  );

  return (
    <div className="space-y-4">
      <div className="panel grid grid-cols-2 gap-3 sm:grid-cols-4 lg:grid-cols-7">
        <label className={`col-span-2 sm:col-span-4 ${members ? "lg:col-span-2" : "lg:col-span-3"}`}>
          <span className="label">Search flowers or owners</span>
          <input className="field py-1.5" value={q} onChange={(e) => { setQ(e.target.value); setLimit(120); }} placeholder="e.g. Peach Moon, or S12.Rosie" autoFocus />
        </label>
        {members && select(tier, setTier, "G-Comp points", [["", "Any"], ["30", "30"], ["28", "28"], ["25", "25"], ["23", "23"], ["21", "21"], ["14", "14"], ["unknown", "Unknown"], ["greens", "Greens"]])}
        {select(rarity, setRarity, "Rarity", [["", "Any"], ...options.rarities.map((r) => [r, r] as [string, string])])}
        {select(season, setSeason, "Season", [["", "Any"], ...options.seasons.map((r) => [r, r] as [string, string])])}
        {select(color, setColor, "Colour", [["", "Any"], ...options.colors.map((r) => [r, r] as [string, string])])}
        {select(owned, setOwned, "Owned", [["", "Any"], ["yes", "Has owners"], ["no", "No owners"]])}
      </div>
      <div className="flex items-center justify-between text-sm text-muted">
        <span>{shown.length} of {flowers.length} flowers</span>
        <label className="flex items-center gap-2">Sort
          <select className="field w-auto py-1" value={sort} onChange={(e) => setSort(e.target.value)}>
            <option value="name">Name</option>{members && <option value="points">Points</option>}<option value="owners">Most owners</option>
          </select>
        </label>
      </div>
      <ul className="grid grid-cols-2 gap-3 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6">
        {shown.slice(0, limit).map((f) => (
          <li key={f.slug}>
            <Link href={`/flowers/${f.slug}`} className="panel flex h-full flex-col gap-2 p-2 transition hover:border-accent/70">
              <FlowerImage src={f.imageUrl} alt={f.name} className="aspect-square w-full" />
              <div className="px-1 text-sm font-semibold leading-tight">{f.name}</div>
              <div className="mt-auto flex flex-wrap items-center gap-1 px-1 pb-1 text-xs">
                {members && <TierChip points={f.points} trackable={f.trackable} />}
                <span className="text-muted">{f.owners.length ? `${f.owners.length} owner${f.owners.length > 1 ? "s" : ""}` : "no owners"}</span>
              </div>
            </Link>
          </li>
        ))}
      </ul>
      {shown.length > limit && (
        <div className="text-center"><button className="btn-ghost" onClick={() => setLimit(limit + 240)}>Show more</button></div>
      )}
    </div>
  );
}
