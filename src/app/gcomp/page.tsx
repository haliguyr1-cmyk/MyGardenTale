import Link from "next/link";
import { listFlowers } from "@/lib/data";
import { fetchBoard } from "@/lib/gcomp";
import { requireViewer } from "@/lib/session";
import { canonicalKey } from "@/lib/names";
import { FlowerImage } from "@/components/FlowerImage";
import { Countdown } from "@/components/Countdown";

export const metadata = { title: "G-Comp board" };

/** Whether a cooldown hasn't ended yet (checked when the page is built on the server). */
function stillCoolingDown(readyAt: string) {
  return new Date(readyAt).getTime() > new Date().getTime();
}

/** The guild competition quest board, with who owns each flower to harvest. Members only. */
export default async function GcompPage() {
  const viewer = await requireViewer();
  const [board, flowers] = await Promise.all([fetchBoard(), listFlowers()]);
  const byId = new Map(flowers.map((f) => [f.id, f]));
  const byKey = new Map(flowers.map((f) => [canonicalKey(f.name), f]));
  const findFlower = (flowerId: number | null | undefined, target: string | null) => {
    if (flowerId != null && byId.has(flowerId)) return byId.get(flowerId)!;
    if (!target) return null;
    const k = canonicalKey(target);
    return byKey.get(k) ?? flowers.find((f) => k.includes(canonicalKey(f.name))) ?? null;
  };
  const mine = new Set(viewer.player ? flowers.filter((f) => f.owners.some((o) => o.playerId === viewer.player!.id)).map((f) => f.id) : []);
  const open = board.slots.filter((s) => (s.state ?? "available") === "available" && s.kind !== "cooldown").length;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-2">
        <div>
          <h1 className="h1">G-Comp Quest Board</h1>
          <p className="text-sm text-muted">
            {board.source === "screenshots"
              ? <>From Quest-tab screenshots{board.updatedBy ? ` by ${board.updatedBy}` : ""} ({board.updatedAt?.toLocaleString("en-CA")}). Post new ones with <code>/gcomp_scan</code> in Discord.</>
              : <>Live from the quest tracker sheet. Or post Quest-tab screenshots with <code>/gcomp_scan</code> in Discord.</>}
          </p>
        </div>
        {board.slots.length > 0 && <p className="text-sm">{open} open quest{open === 1 ? "" : "s"}</p>}
      </div>
      {!board.configured && <p className="panel text-sm">No board yet. Post your Quest-tab screenshots with <code>/gcomp_scan</code> in Discord{viewer.isAdmin ? <>, or connect the Apps Script sheet on the <Link href="/admin" className="link">Admin</Link> page</> : ""}.</p>}
      {board.error && <p className="panel border-red-400/50 text-sm">{board.error}</p>}
      <ol className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
        {board.slots.map((s) => {
          const f = s.kind === "harvest" ? findFlower(s.flowerId, s.target) : null;
          const members = f?.owners.filter((o) => o.isMember) ?? [];
          const state = s.state ?? (s.kind === "cooldown" ? "cooldown" : "available");
          const ready = s.readyAt && stillCoolingDown(s.readyAt) ? s.readyAt : null;
          return (
            <li key={s.slot} className={`panel flex gap-3 p-3 ${s.gold ? "border-gold/70" : ""} ${state !== "available" ? "opacity-60" : ""}`}>
              <span className="w-7 shrink-0 text-right font-bold text-gold">{s.slot}.</span>
              {f ? <Link href={`/flowers/${f.slug}`} className="shrink-0"><FlowerImage src={f.imageUrl ?? s.image ?? null} alt={f.name} className="h-14 w-14" /></Link>
                : s.image && state !== "cooldown" ? <FlowerImage src={s.image} alt="" className="h-14 w-14 shrink-0" /> : null}
              <div className="min-w-0 space-y-1 text-sm">
                <div className="font-semibold">
                  {state === "cooldown" ? "⏳ Cooldown" : f ? <Link href={`/flowers/${f.slug}`} className="link">{s.label}</Link> : s.label}
                </div>
                <div className="flex flex-wrap gap-1 text-xs">
                  {s.points != null && state === "available" && <span className="chip">{s.points} pts{s.gold ? " · gold ×2" : ""}</span>}
                  {state === "ongoing" && <span className="chip">Ongoing</span>}
                  {state === "cooldown" && <span className="chip">{ready ? <>ready in <Countdown to={ready} /></> : "may be ready now"}</span>}
                </div>
                {f && state !== "cooldown" && (
                  <div className="text-xs text-muted">
                    {mine.has(f.id) && <span className="mr-1 text-moss">✓ you have it ·</span>}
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
