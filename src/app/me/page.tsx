import Link from "next/link";
import { db, t } from "@/db";
import { asc } from "drizzle-orm";
import { getPlayer } from "@/lib/data";
import { requireViewer } from "@/lib/session";
import { addMyFlowers, discardUploads, linkPlayer, saveGalleryReview } from "@/app/actions";
import { GalleryUpload, RefreshWhileWaiting } from "@/components/GalleryUpload";
import { MAX_ACTIVE_UPLOADS, myUploads } from "@/lib/uploads";
import { SubmitButton } from "@/components/SubmitButton";
import { FlowerPicker } from "@/components/FlowerPicker";

export const metadata = { title: "Me" };

const ERRORS: Record<string, string> = {
  missing: "Fill in both your server number and in-game name.",
  taken: "That in-game name is already linked to another Discord account. Ask a President or Vice President to unlink it.",
};

export default async function MePage({ searchParams }: PageProps<"/me">) {
  const viewer = await requireViewer();
  const { error, saved } = await searchParams;
  const me = viewer.player ? await getPlayer(viewer.player.id) : null;
  const all = me ? await db.select({ id: t.flowers.id, name: t.flowers.name, imageUrl: t.flowers.imageUrl }).from(t.flowers).orderBy(asc(t.flowers.name)) : [];
  const owned = new Set(me?.flowers.map((f) => f.id));
  const up = me ? await myUploads(me.id) : null;

  return (
    <div className="space-y-5">
      <h1 className="h1">Me</h1>
      {typeof error === "string" && ERRORS[error] && <p className="panel border-red-400/50 text-sm">{ERRORS[error]}</p>}

      <form action={linkPlayer} className="panel space-y-3">
        <h2 className="h2">{me ? "Your in-game name" : "Link your in-game name"}</h2>
        <p className="text-sm text-muted">
          Use the name and server the flower sheet lists you under (e.g. <b>S12.Rosie</b> = server 12, name Rosie).
          If you&apos;re already listed as an owner, your flowers come with you.
        </p>
        <div className="flex flex-wrap items-end gap-2">
          <label><span className="label">Server</span><input name="server" type="number" min={1} defaultValue={me?.server} required className="field w-24 py-1.5" /></label>
          <label className="min-w-48 flex-1"><span className="label">In-game name</span><input name="name" defaultValue={me?.name} required className="field py-1.5" /></label>
          <button className="btn">{me ? "Change" : "Link"}</button>
        </div>
      </form>

      {me && (
        <>
          <div className="panel flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="h2">Your flowers ({me.flowers.length})</h2>
              <p className="text-sm text-muted">{me.flowers.reduce((s, f) => s + (f.points ?? 0), 0)} G-Comp points worth.</p>
            </div>
            <Link href={`/players/${me.id}`} className="btn-ghost">See / remove them</Link>
          </div>
          {typeof saved === "string" && <p className="panel border-moss/60 text-sm">✅ Added {saved} flower{saved === "1" ? "" : "s"} from your screenshots.</p>}
          {up && (
            <section className="panel space-y-3">
              <h2 className="h2">Add flowers from screenshots</h2>
              <p className="text-sm text-muted">
                In the game open <b>Gallery → Flowers</b> and screenshot each page (9 cards). Upload up to {MAX_ACTIVE_UPLOADS} at a time:
                the guild bot reads them, skips greyed-out &quot;Not cultivated&quot; cards, and shows you what it found before anything is saved.
              </p>
              <GalleryUpload room={MAX_ACTIVE_UPLOADS - up.total} max={MAX_ACTIVE_UPLOADS} />
              <RefreshWhileWaiting waiting={up.waiting} />
              {up.waiting > 0 && <p className="text-sm">⏳ {up.waiting} screenshot{up.waiting === 1 ? "" : "s"} waiting for the bot… (this page updates by itself; if the bot&apos;s PC is off they wait until it&apos;s back)</p>}
              {up.failed.length > 0 && <p className="text-sm text-red-300">{up.failed.length} screenshot(s) couldn&apos;t be read: {[...new Set(up.failed.map((f) => f.error ?? "unknown error"))].join("; ")}</p>}
              {up.done > 0 && (
                <form action={saveGalleryReview} className="space-y-3 border-t border-line pt-3">
                  <h3 className="font-semibold">Found in {up.done} screenshot{up.done === 1 ? "" : "s"}</h3>
                  <p className="text-sm text-muted">
                    {up.fresh.length} new · {up.already} already yours{up.notGrown.length ? ` · ${up.notGrown.length} not cultivated (skipped)` : ""}{up.unknown.length ? ` · ${up.unknown.length} not recognised` : ""}.
                    Untick anything that&apos;s wrong; ones marked &quot;check&quot; were a partial read.
                  </p>
                  {up.fresh.length > 0 && (
                    <ul className="grid gap-1 sm:grid-cols-2 lg:grid-cols-3">
                      {up.fresh.map((f) => (
                        <li key={f.flowerId}>
                          <label className="flex cursor-pointer items-center gap-2 rounded-md px-2 py-1 text-sm hover:bg-white/5">
                            <input type="checkbox" name="flowerId" value={f.flowerId} defaultChecked={f.sure} />
                            {f.imageUrl ? <img src={f.imageUrl} alt="" className="h-7 w-7 object-contain" loading="lazy" referrerPolicy="no-referrer" /> : <span className="w-7 text-center">🌸</span>}
                            <span>{f.name}{!f.sure && <span className="text-xs text-gold"> · check (read “{f.read}”)</span>}</span>
                          </label>
                        </li>
                      ))}
                    </ul>
                  )}
                  {up.unknown.length > 0 && (
                    <div className="text-sm">
                      <p className="text-muted">Not recognised: {up.unknown.join(", ")}</p>
                      {up.unknown.map((n) => <input key={n} type="hidden" name="unknown" value={n} />)}
                      <label className="mt-1 flex items-center gap-2"><input type="checkbox" name="report" value="1" defaultChecked /> Tell the admins about these</label>
                    </div>
                  )}
                  <div className="flex flex-wrap gap-2">
                    <SubmitButton className="btn" pending="Saving…">Save ticked flowers</SubmitButton>
                  </div>
                </form>
              )}
              {up.total > 0 && <form action={discardUploads}><button className="btn-ghost">Clear these screenshots</button></form>}
            </section>
          )}
          <form action={addMyFlowers} className="panel space-y-3">
            <h2 className="h2">Add flowers by hand</h2>
            <p className="text-sm text-muted">Or tick them by hand, then save.</p>
            <FlowerPicker flowers={all.filter((f) => !owned.has(f.id))} />
          </form>
        </>
      )}
    </div>
  );
}
