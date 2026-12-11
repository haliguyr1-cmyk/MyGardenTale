import Link from "next/link";
import { listFlowers } from "@/lib/data";
import { fetchBoard, latestGcompBatch, MAX_GCOMP_SHOTS } from "@/lib/gcomp";
import { requireViewer } from "@/lib/session";
import { canonicalKey } from "@/lib/names";
import { FlowerImage } from "@/components/FlowerImage";
import { Countdown } from "@/components/Countdown";
import { GcompUpload } from "@/components/GcompUpload";
import { RefreshWhileWaiting } from "@/components/GalleryUpload";
import { SubmitButton } from "@/components/SubmitButton";
import { nameGcompSlot } from "@/app/actions";

export const metadata = { title: "G-Comp board" };

/** Whether a cooldown hasn't ended yet (checked when the page is built on the server). */
function stillCoolingDown(readyAt: string) {
  return new Date(readyAt).getTime() > new Date().getTime();
}

/** The guild competition quest board, with who owns each flower to harvest. Members only. */
export default async function GcompPage() {
  const viewer = await requireViewer();
  const [board, flowers, batch] = await Promise.all([fetchBoard(), listFlowers(), viewer.isMod ? latestGcompBatch() : null]);
  const waiting = batch && (batch.status === "pending" || batch.status === "reading") ? 1 : 0;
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
            {board.configured
              ? <>From Quest-tab screenshots{board.updatedBy ? ` by ${board.updatedBy}` : ""} ({board.updatedAt?.toLocaleString("en-CA")}). Admins and moderators update it here or with <code>/gcomp_scan</code> in Discord.</>
              : <>Rebuilt from Quest-tab screenshots that admins and moderators post here or with <code>/gcomp_scan</code> in Discord.</>}
          </p>
        </div>
        {board.slots.length > 0 && <p className="text-sm">{open} open quest{open === 1 ? "" : "s"}</p>}
      </div>
      {viewer.isMod && (
        <section className="panel space-y-2 text-sm">
          <RefreshWhileWaiting waiting={waiting} />
          <h2 className="h2">Update the board</h2>
          <p className="text-muted">In the game open G-Comp → <b>Quest</b>, take a screenshot, scroll down 9 cards and repeat (8 screenshots cover all 66 slots). Pick them all here at once (up to {MAX_GCOMP_SHOTS}); the bot reads them and updates this page and the Discord board.</p>
          <GcompUpload max={MAX_GCOMP_SHOTS} />
          {batch && (
            <p className={batch.status === "failed" ? "text-red-300" : "text-muted"}>
              {batch.status === "pending" && "⏳ Waiting for the bot… (this page updates by itself; if the bot's PC is off it waits until it's back)"}
              {batch.status === "reading" && "🔎 The bot is reading the screenshots…"}
              {batch.status === "done" && batch.result && <>✅ Last scan ({batch.by}, {batch.updatedAt.toLocaleString("en-CA")}): {batch.result.slots} slots read, {batch.result.recognised} pictures recognised{batch.result.unknown ? `, ${batch.result.unknown} need a name (below)` : ""}{batch.result.unreadable ? `, ${batch.result.unreadable} screenshot(s) didn't look like the Quest tab` : ""}.</>}
              {batch.status === "failed" && <>❌ The last scan failed: {batch.error ?? "unknown error"}</>}
            </p>
          )}
        </section>
      )}
      {!board.configured && !viewer.isMod && <p className="panel text-sm">No board yet. Admins and moderators post Quest-tab screenshots here or with <code>/gcomp_scan</code> in Discord.</p>}
      {viewer.isMod && <datalist id="gcomp-names">{flowers.map((f) => <option key={f.id} value={f.name} />)}</datalist>}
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
                {viewer.isMod && state !== "cooldown" && !f && s.label === "Unknown quest" && (
                  <form action={nameGcompSlot} className="flex gap-1">
                    <input type="hidden" name="slot" value={s.slot} />
                    <input name="name" list="gcomp-names" required placeholder="Name this card…" className="field py-1 text-xs" />
                    <SubmitButton className="btn-ghost text-xs">Save</SubmitButton>
                  </form>
                )}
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
