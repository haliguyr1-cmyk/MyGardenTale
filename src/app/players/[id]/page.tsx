import Link from "next/link";
import { notFound } from "next/navigation";
import { getPlayer } from "@/lib/data";
import { requireViewer } from "@/lib/session";
import { FlowerImage } from "@/components/FlowerImage";
import { TierChip } from "@/components/TierChip";
import { toggleOwner, unlinkPlayer } from "@/app/actions";
import { MemberHistory } from "@/components/MemberHistory";

export default async function PlayerPage({ params }: PageProps<"/players/[id]">) {
  const viewer = await requireViewer();
  const p = await getPlayer(Number((await params).id));
  if (!p) notFound();
  const canEdit = viewer.isAdmin || viewer.player?.id === p.id;
  const points = p.flowers.reduce((s, f) => s + (f.points ?? 0), 0);
  return (
    <div className="space-y-4">
      <Link href="/players" className="text-sm text-muted hover:text-parchment">← Players</Link>
      <div className="flex flex-wrap items-center gap-3">
        {p.avatarUrl && <img src={p.avatarUrl} alt="" className="h-12 w-12 rounded-full" />}
        <div>
          <h1 className="h1">{p.name}</h1>
          <p className="text-sm text-muted">Server {p.server}{p.discordName ? ` · Discord: ${p.discordName}` : ""} · {p.flowers.length} flowers · {points.toLocaleString("en-CA")} flower points</p>
        </div>
        {viewer.isAdmin && p.discordId && (
          <form action={unlinkPlayer} className="ml-auto"><input type="hidden" name="id" value={p.id} /><button className="btn-ghost">Unlink Discord</button></form>
        )}
      </div>
      <MemberHistory player={{ ...p, statsDay: p.statsDay ? String(p.statsDay) : null }} />
      <h2 className="h2">Flowers ({p.flowers.length})</h2>
      {canEdit && <p className="text-xs text-muted">Add flowers from a flower&apos;s page, or in bulk on <Link href="/me" className="link">Me</Link>. Remove one with ✕.</p>}
      <ul className="grid grid-cols-2 gap-3 sm:grid-cols-3 md:grid-cols-5">
        {p.flowers.map((f) => (
          <li key={f.id} className="panel relative space-y-1.5 p-2">
            <Link href={`/flowers/${f.slug}`} className="block space-y-1.5">
              <FlowerImage src={f.imageUrl} alt={f.name} className="aspect-square w-full" />
              <div className="text-sm font-semibold leading-tight">{f.name}</div>
            </Link>
            <TierChip points={f.points} />
            {canEdit && (
              <form action={toggleOwner} className="absolute right-2 top-2">
                <input type="hidden" name="flowerId" value={f.id} /><input type="hidden" name="playerId" value={p.id} /><input type="hidden" name="own" value="0" />
                <button className="rounded-full bg-black/60 px-2 text-xs hover:bg-red-500/60" title="Remove">✕</button>
              </form>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}
