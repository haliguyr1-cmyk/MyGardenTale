import Link from "next/link";
import { listFlowers } from "@/lib/data";
import { fetchBoard } from "@/lib/gcomp";
import { requireViewer } from "@/lib/session";
import { canonicalKey } from "@/lib/names";

export const metadata = { title: "G-Comp board" };

/** The guild competition quest board, with who owns each flower to harvest. Members only. */
export default async function GcompPage() {
  const viewer = await requireViewer();
  const [board, flowers] = await Promise.all([fetchBoard(), listFlowers()]);
  const byKey = new Map(flowers.map((f) => [canonicalKey(f.name), f]));
  const findFlower = (target: string | null) => {
    if (!target) return null;
    const k = canonicalKey(target);
    return byKey.get(k) ?? flowers.find((f) => k.includes(canonicalKey(f.name))) ?? null;
  };
  const mine = new Set(viewer.player ? flowers.filter((f) => f.owners.some((o) => o.playerId === viewer.player!.id)).map((f) => f.id) : []);
  const kindStyle: Record<string, string> = { harvest: "border-moss/60", purchase: "border-gold/50", complete: "border-accent/50", cooldown: "opacity-50", empty: "opacity-40" };

  return (
    <div className="space-y-4">
      <div>
        <h1 className="h1">G-Comp Quest Board</h1>
        <p className="text-sm text-muted">Live from the quest tracker sheet. Harvest quests show who in the guild owns that flower.</p>
      </div>
      {!board.configured && <p className="panel text-sm">The board isn&apos;t connected yet. {viewer.isAdmin ? <>Paste the Apps Script link on the <Link href="/admin" className="link">Admin</Link> page (or use <code>/gcomp webhook</code> in Discord).</> : "Ask an admin to connect it."}</p>}
      {board.error && <p className="panel border-red-400/50 text-sm">{board.error}</p>}
      <ol className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
        {board.slots.map((s) => {
          const f = s.kind === "harvest" ? findFlower(s.target) : null;
          const members = f?.owners.filter((o) => o.isMember) ?? [];
          return (
            <li key={s.slot} className={`panel flex gap-3 p-3 ${kindStyle[s.kind]}`}>
              <span className="w-7 shrink-0 text-right font-bold text-gold">{s.slot}.</span>
              <div className="min-w-0 space-y-1 text-sm">
                <div className="font-semibold">{f ? <Link href={`/flowers/${f.slug}`} className="link">{s.label}</Link> : s.label}</div>
                {f && (
                  <div className="text-xs text-muted">
                    {mine.has(f.id) && <span className="mr-1 text-moss">✓ you have it ·</span>}
                    {f.points != null && <span>{f.points} pts · </span>}
                    {members.length ? `Guild owners: ${members.map((o) => o.name).join(", ")}` : f.owners.length ? `${f.owners.length} owner(s), none in our Discord` : "No known owners"}
                  </div>
                )}
              </div>
            </li>
          );
        })}
      </ol>
    </div>
  );
}
