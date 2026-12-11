import Link from "next/link";
import { desc } from "drizzle-orm";
import { db, t } from "@/db";
import { requireAdmin, envAdminIds, type AdminInfo } from "@/lib/session";
import { getSetting } from "@/lib/settings";
import { flowersNotOnWiki, type WikiSyncResult } from "@/lib/wiki";
import { clearMissingReports, mergeFlowerInto, runWikiSync, saveGcompWebhook, uploadImport } from "@/app/actions";
import { SubmitButton } from "@/components/SubmitButton";

export const metadata = { title: "Admin" };

const ERRORS: Record<string, string> = {
  nofile: "Choose an Excel file first.",
  badfile: "That file couldn't be read as an Excel workbook (.xlsx).",
  empty: "Nothing found in that file. It needs a FLOWER LIST tab (COLOUR | VALUE | FLOWER | OWNERS), or CONTRIBUTION / HIST / COMP STATS / GONE.",
  webhook: "That doesn't look like a Google Apps Script link (https://script.google.com/macros/s/…/exec).",
};

export default async function AdminPage({ searchParams }: PageProps<"/admin">) {
  await requireAdmin();
  const sp = await searchParams;
  const [sync, info, webhook, notOnWiki, reports, recent, wikiFlowers] = await Promise.all([
    getSetting<WikiSyncResult>("wikiSync"), getSetting<AdminInfo>("adminInfo"), getSetting<string>("gcompWebhook"),
    flowersNotOnWiki(), db.select().from(t.missingReports).orderBy(desc(t.missingReports.createdAt)).limit(50),
    db.select().from(t.imports).orderBy(desc(t.imports.createdAt)).limit(5),
    db.select({ id: t.flowers.id, name: t.flowers.name }).from(t.flowers),
  ]);
  const onWiki = wikiFlowers.filter((f) => !notOnWiki.some((n) => n.id === f.id)).sort((a, b) => a.name.localeCompare(b.name));
  const imported = typeof sp.imported === "string" ? recent.find((r) => String(r.id) === sp.imported) : null;

  return (
    <div className="space-y-5">
      <h1 className="h1">Admin</h1>
      {typeof sp.error === "string" && ERRORS[sp.error] && <p className="panel border-red-400/50 text-sm">{ERRORS[sp.error]}</p>}
      {imported?.summary && (
        <p className="panel border-moss/60 text-sm">
          ✅ Imported <b>{imported.filename}</b> ({imported.mode}): {String(imported.summary.flowers)} flowers, {String(imported.summary.ownersAdded)} owners added,
          {" "}{String(imported.summary.ownersRemoved)} removed, {String(imported.summary.newPlayers)} new players.
          {imported.summary.guild ? <> Guild: {String((imported.summary.guild as Record<string, unknown>).members)} members, {String((imported.summary.guild as Record<string, unknown>).days)} daily entries, {String((imported.summary.guild as Record<string, unknown>).weeks)} G-Comp weeks.</> : null}
        </p>
      )}

      <section className="panel space-y-3">
        <h2 className="h2">Wiki sync</h2>
        <p className="text-sm text-muted">Names, pictures and details come from the My Garden Tale wiki, once a day automatically. Renamed flowers keep their owners; old names keep working in searches.</p>
        {sync && (
          <p className={`text-sm ${sync.ok ? "" : "text-red-300"}`}>
            Last run {new Date(sync.at).toLocaleString("en-CA")}: {sync.ok
              ? <>{sync.onWiki} flowers on the wiki, {sync.added.length} new, {sync.renamed.length} renamed.</>
              : sync.error}
          </p>
        )}
        {sync?.ok && sync.added.length > 0 && <p className="text-xs text-muted">New: {sync.added.slice(0, 30).join(", ")}{sync.added.length > 30 ? "…" : ""}</p>}
        {sync?.ok && sync.renamed.length > 0 && <p className="text-xs text-muted">Renamed: {sync.renamed.map(([a, b]) => `${a} → ${b}`).join(", ")}</p>}
        <form action={runWikiSync}><SubmitButton className="btn" pending="Syncing… (up to a minute)">Sync from the wiki now</SubmitButton></form>
      </section>

      <section className="panel space-y-3">
        <h2 className="h2">Flower sheet (Excel)</h2>
        <p className="text-sm text-muted">
          Upload the guild sheet (.xlsx): <i>FLOWER LIST</i> (COLOUR | VALUE | FLOWER | OWNERS), plus <i>CONTRIBUTION</i>, <i>HIST …</i>,
          <i>COMP STATS</i> and <i>GONE</i> if it has them. The older multi-tab flower layout works too.
          You&apos;ll see a preview and choose <b>Merge</b> or <b>Replace</b> (flowers only) before anything changes.
        </p>
        <form action={uploadImport} className="flex flex-wrap items-center gap-2">
          <input type="file" name="file" accept=".xlsx,.xlsm" required className="text-sm" />
          <SubmitButton className="btn" pending="Reading…">Upload and preview</SubmitButton>
          <a href="/api/export" className="btn-gold ml-auto">⬇ Download Excel</a>
        </form>
        {recent.length > 0 && (
          <ul className="text-xs text-muted">
            {recent.map((r) => (
              <li key={r.id}>{r.createdAt.toLocaleString("en-CA")} · {r.filename} · {r.status === "preview" ? <Link className="link" href={`/admin/import/${r.id}`}>waiting for a choice</Link> : `${r.status}${r.mode ? ` (${r.mode})` : ""}`}</li>
            ))}
          </ul>
        )}
      </section>

      <section className="panel space-y-3">
        <h2 className="h2">Flowers not on the wiki ({notOnWiki.length})</h2>
        <p className="text-sm text-muted">Names from the sheet that didn&apos;t match a wiki page: usually a misspelling or an old name. Pick the wiki flower it really is to move its owners over (the sheet name is kept as an alias). Leave it if the wiki is just missing that flower.</p>
        <ul className="divide-y divide-line">
          {notOnWiki.map((f) => (
            <li key={f.id} className="flex flex-wrap items-center gap-2 py-2 text-sm">
              <Link href={`/flowers/${f.slug}`} className="link min-w-48 flex-1">{f.name}</Link>
              <form action={mergeFlowerInto} className="flex gap-2">
                <input type="hidden" name="id" value={f.id} />
                <select name="into" className="field w-64 py-1" required defaultValue="">
                  <option value="" disabled>It&apos;s really…</option>
                  {onWiki.map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}
                </select>
                <button className="btn-ghost">Merge</button>
              </form>
            </li>
          ))}
        </ul>
      </section>

      <section className="panel space-y-3">
        <h2 className="h2">G-Comp board</h2>
        <form action={saveGcompWebhook} className="flex flex-wrap gap-2">
          <input name="url" defaultValue={webhook ?? ""} placeholder="https://script.google.com/macros/s/…/exec" className="field min-w-72 flex-1 py-1.5" />
          <button className="btn-ghost">Save</button>
        </form>
        <p className="text-xs text-muted">The same Apps Script link the Android scanner and <code>/gcomp webhook</code> use. Setting it in Discord updates it here too.</p>
      </section>

      <section className="panel space-y-3">
        <div className="flex items-center justify-between">
          <h2 className="h2">Missing-flower reports ({reports.length})</h2>
          {reports.length > 0 && <form action={clearMissingReports}><button className="btn-ghost">Clear all</button></form>}
        </div>
        <p className="text-xs text-muted">Names members scanned that matched no flower. If the wiki has it under another name, the next sync or a merge above fixes it.</p>
        <ul className="text-sm">{reports.map((r) => <li key={r.id}>“{r.rawName}” · {r.reportedByName} · {r.createdAt.toLocaleDateString("en-CA")}</li>)}</ul>
      </section>

      <section className="panel space-y-2 text-sm">
        <h2 className="h2">Who has admin</h2>
        <p className="text-muted">Discord roles: <b>{(info?.roleNames ?? ["President", "Vice President"]).join(", ")}</b> (set with <code>ADMIN_ROLE_NAMES</code> in the bot&apos;s .env).</p>
        {info ? (
          <p>The bot last reported {info.userIds.length} admin(s){info.at ? ` on ${new Date(info.at).toLocaleString("en-CA")}` : ""}.
            {info.missing?.length ? <span className="text-red-300"> Roles not found on the server: {info.missing.join(", ")}.</span> : null}</p>
        ) : <p className="text-red-300">The bot hasn&apos;t reported the roles yet. Start it once with BOT_API_KEY set.</p>}
        {envAdminIds().length > 0 && <p className="text-muted">Plus {envAdminIds().length} account(s) in ADMIN_DISCORD_IDS.</p>}
      </section>
    </div>
  );
}

