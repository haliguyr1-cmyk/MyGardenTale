import Link from "next/link";
import { db, t } from "@/db";
import { asc } from "drizzle-orm";
import { getPlayer } from "@/lib/data";
import { requireViewer } from "@/lib/session";
import { addMyFlowers, linkPlayer } from "@/app/actions";
import { FlowerPicker } from "@/components/FlowerPicker";

export const metadata = { title: "Me" };

const ERRORS: Record<string, string> = {
  missing: "Fill in both your server number and in-game name.",
  taken: "That in-game name is already linked to another Discord account. Ask a President or Vice President to unlink it.",
};

export default async function MePage({ searchParams }: PageProps<"/me">) {
  const viewer = await requireViewer();
  const { error } = await searchParams;
  const me = viewer.player ? await getPlayer(viewer.player.id) : null;
  const all = me ? await db.select({ id: t.flowers.id, name: t.flowers.name, imageUrl: t.flowers.imageUrl }).from(t.flowers).orderBy(asc(t.flowers.name)) : [];
  const owned = new Set(me?.flowers.map((f) => f.id));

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
          <form action={addMyFlowers} className="panel space-y-3">
            <h2 className="h2">Add flowers you own</h2>
            <p className="text-sm text-muted">Tick every flower you have, then save. In Discord, <code>/flower_update_myflowers</code> reads them from screenshots of your gallery.</p>
            <FlowerPicker flowers={all.filter((f) => !owned.has(f.id))} />
          </form>
        </>
      )}
    </div>
  );
}
