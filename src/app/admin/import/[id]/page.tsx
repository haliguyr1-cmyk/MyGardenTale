import Link from "next/link";
import { notFound } from "next/navigation";
import { eq } from "drizzle-orm";
import { db, t } from "@/db";
import { requireAdmin } from "@/lib/session";
import { planImport } from "@/lib/import";
import { planGuild } from "@/lib/guild-import";
import { finishImport } from "@/app/actions";
import { SubmitButton } from "@/components/SubmitButton";

export const metadata = { title: "Import preview" };

/** What an uploaded workbook would change, for both choices. Nothing is saved until a button is pressed. */
export default async function ImportPreview({ params, searchParams }: PageProps<"/admin/import/[id]">) {
  await requireAdmin();
  const id = Number((await params).id);
  const { error } = await searchParams;
  const [imp] = await db.select().from(t.imports).where(eq(t.imports.id, id));
  if (!imp) notFound();
  if (imp.status !== "preview") return <p className="panel">This upload was already {imp.status}. <Link href="/admin" className="link">Back to Admin</Link></p>;
  const [merge, replace, guild] = await Promise.all([
    planImport(imp.parsed, "merge"), planImport(imp.parsed, "replace"), imp.guild ? planGuild(imp.guild) : null,
  ]);
  const short = (d: string | null) => (d ? new Date(d + "T12:00:00Z").toLocaleDateString("en-CA", { month: "short", day: "numeric", year: "numeric", timeZone: "UTC" }) : "");
  const owners = imp.parsed.reduce((s, f) => s + f.owners.length, 0);

  return (
    <div className="space-y-5">
      <Link href="/admin" className="text-sm text-muted hover:text-parchment">← Admin</Link>
      <div>
        <h1 className="h1">Import preview</h1>
        <p className="text-sm text-muted"><b>{imp.filename}</b>: {merge.flowersInFile} flowers, {owners} owner entries. Nothing has changed yet.</p>
      </div>
      {error === "confirm" && <p className="panel border-red-400/50 text-sm">Type REPLACE in the box to confirm a replace.</p>}

      {guild && (
        <section className="panel space-y-2 border-gold/50">
          <h2 className="h2">Guild data in this sheet</h2>
          <ul className="list-disc pl-5 text-sm">
            {guild.members > 0 && <li><b>{guild.members}</b> members on the roster (CONTRIBUTION): roles, levels and contribution update; anyone no longer on it is marked as a former member</li>}
            {guild.days > 0 && <li><b>{guild.days}</b> daily construction / G-Comp entries, {short(guild.firstDay)} to {short(guild.lastDay)}</li>}
            {guild.snapshots > 0 && <li><b>{guild.snapshots}</b> month-end totals (HIST tabs)</li>}
            {guild.weeks > 0 && <li><b>{guild.weeks}</b> weeks of G-Comp results (COMP STATS)</li>}
            {guild.gone > 0 && <li><b>{guild.gone}</b> former members (GONE)</li>}
            {guild.newPlayers > 0 && <li>{guild.newPlayers} players not seen before</li>}
          </ul>
          <p className="text-xs text-muted">Saved with either button below. It only adds and updates (by member and day), so uploading the same sheet again changes nothing.</p>
        </section>
      )}

      {merge.newFlowers.length > 0 && (
        <section className="panel space-y-2">
          <h2 className="h2">{merge.newFlowers.length} names don&apos;t match any flower yet</h2>
          <p className="text-sm text-muted">They&apos;ll be added as &quot;not on the wiki&quot;. Afterwards you can merge each into the right wiki flower on the Admin page. If most flowers are listed here, run the wiki sync first.</p>
          <p className="text-sm">{merge.newFlowers.join(", ")}</p>
        </section>
      )}

      <div className="grid gap-4 md:grid-cols-2">
        <form action={finishImport} className="panel space-y-3 border-moss/60">
          <input type="hidden" name="id" value={id} />
          <h2 className="h2">Merge</h2>
          <p className="text-sm text-muted">Adds what&apos;s new. Never removes an owner. Points are only filled in where we don&apos;t have any.</p>
          <ul className="list-disc pl-5 text-sm">
            <li>{merge.ownersAdded} owners added ({merge.newPlayers} new players)</li>
            <li>{merge.pointChanges.length} flowers get points</li>
            {merge.pointConflicts.length > 0 && <li>{merge.pointConflicts.length} have different points in the file (kept as they are): {merge.pointConflicts.slice(0, 8).map((c) => `${c.name} ${c.current}→${c.file}`).join(", ")}{merge.pointConflicts.length > 8 ? "…" : ""}</li>}
          </ul>
          <SubmitButton name="mode" value="merge" className="btn" pending="Merging…">Merge</SubmitButton>
        </form>

        <form action={finishImport} className="panel space-y-3 border-red-400/50">
          <input type="hidden" name="id" value={id} />
          <h2 className="h2">Replace</h2>
          <p className="text-sm text-muted">The file becomes the truth for owners and points. Owners not in the file are removed; flowers not in the file keep their wiki details.</p>
          <ul className="list-disc pl-5 text-sm">
            <li>{replace.ownersAdded} owners added, <b>{replace.ownersRemoved} removed</b></li>
            <li>{replace.pointChanges.length} flowers&apos; points change</li>
          </ul>
          <label className="block"><span className="label">Type REPLACE to confirm</span><input name="confirm" className="field py-1.5" autoComplete="off" /></label>
          <SubmitButton name="mode" value="replace" className="btn-danger" pending="Replacing…">Replace</SubmitButton>
        </form>
      </div>

      <form action={finishImport}>
        <input type="hidden" name="id" value={id} />
        <button name="mode" value="discard" className="btn-ghost">Discard this upload</button>
      </form>
    </div>
  );
}
