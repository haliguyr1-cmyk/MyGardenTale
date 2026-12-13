import Link from "next/link";
import { desc, isNotNull } from "drizzle-orm";
import { db, t } from "@/db";
import { requireAdmin, envAdminIds, getExtraAdmins, type AdminInfo } from "@/lib/session";
import { getSetting } from "@/lib/settings";
import type { AuthProblem } from "@/auth";
import type { PageProblem } from "@/lib/problems";
import { flowersNotOnWiki, type WikiSyncResult } from "@/lib/wiki";
import { clearMissingReports, grantAdmin, mergeFlowerInto, revokeAdmin, runWikiSync, uploadImport } from "@/app/actions";
import { SubmitButton } from "@/components/SubmitButton";

export const metadata = { title: "Admin" };

const ERRORS: Record<string, string> = {
  nofile: "Choose an Excel file first.",
  badfile: "That file couldn't be read as an Excel workbook (.xlsx).",
  empty: "Nothing found in that file. It needs a FLOWER LIST tab (COLOUR | VALUE | FLOWER | OWNERS), or CONTRIBUTION / HIST / COMP STATS / GONE.",
};

export default async function AdminPage({ searchParams }: PageProps<"/admin">) {
  await requireAdmin();
  const sp = await searchParams;
  const [sync, info, notOnWiki, reports, recent, wikiFlowers] = await Promise.all([
    getSetting<WikiSyncResult>("wikiSync"), getSetting<AdminInfo>("adminInfo"),
    flowersNotOnWiki(), db.select().from(t.missingReports).orderBy(desc(t.missingReports.createdAt)).limit(50),
    db.select().from(t.imports).orderBy(desc(t.imports.createdAt)).limit(5),
    db.select({ id: t.flowers.id, name: t.flowers.name }).from(t.flowers),
  ]);
  const [extra, linked] = await Promise.all([
    getExtraAdmins(),
    db.select({ id: t.players.id, name: t.players.name, server: t.players.server, discordId: t.players.discordId }).from(t.players).where(isNotNull(t.players.discordId)),
  ]);
  const problems = (await getSetting<AuthProblem[]>("authProblems")) ?? [];
  const crashes = (await getSetting<PageProblem[]>("pageProblems")) ?? [];
  const grantable = linked.filter((p) => !extra.some((a) => a.id === p.discordId)).sort((a, b) => a.name.localeCompare(b.name));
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
        <h3 className="pt-2 font-semibold">Admins added by name ({extra.length})</h3>
        <p className="text-muted">Admin on the bot and the website without the Discord role. Add someone with <code>/admin_add @member</code> in Discord, or pick a member who has linked their in-game name.</p>
        {extra.length > 0 && (
          <ul className="space-y-1">
            {extra.map((a) => (
              <li key={a.id} className="flex items-center gap-3">
                <span><b>{a.name}</b>{a.by ? <span className="text-muted"> · added by {a.by}</span> : null}</span>
                <form action={revokeAdmin}><input type="hidden" name="id" value={a.id} /><SubmitButton className="btn-ghost text-xs">Remove</SubmitButton></form>
              </li>
            ))}
          </ul>
        )}
        {grantable.length > 0 && (
          <form action={grantAdmin} className="flex flex-wrap items-center gap-2">
            <select name="playerId" className="input max-w-xs" required defaultValue="">
              <option value="" disabled>Choose a linked member…</option>
              {grantable.map((p) => <option key={p.id} value={p.id}>S{p.server}.{p.name}</option>)}
            </select>
            <SubmitButton className="btn">Make admin</SubmitButton>
          </form>
        )}
      </section>

      <section className="panel space-y-2 text-sm">
        <h2 className="h2">Recent login problems</h2>
        {problems.length === 0 ? <p className="text-muted">None recorded.</p> : (
          <ul className="space-y-1">
            {problems.map((p, i) => (
              <li key={i}>
                <span className="text-muted">{new Date(p.at).toLocaleString("en-CA", { timeZone: "America/Halifax" })}</span> · <b>{explainLogin(p.type)}</b>
                {p.detail && <span className="text-muted"> ({p.detail})</span>}
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="panel space-y-2 text-sm">
        <h2 className="h2">Recent page errors</h2>
        <p className="text-muted">Pages that crashed (&quot;Something went wrong loading this page&quot;), on the site&apos;s server or in someone&apos;s browser.</p>
        {crashes.length === 0 ? <p className="text-muted">None recorded.</p> : (
          <ul className="space-y-2">
            {crashes.map((p, i) => (
              <li key={i}>
                <span className="text-muted">{new Date(p.at).toLocaleString("en-CA", { timeZone: "America/Halifax" })} · {p.where === "server" ? "server" : "browser"} · {p.path}</span>
                <div className="break-words font-mono text-xs">{p.message}{p.digest ? ` (code ${p.digest})` : ""}</div>
                {p.browser && <div className="break-words text-xs text-muted">{p.browser}</div>}
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}

/** Plain words for Auth.js error types. */
function explainLogin(type: string) {
  switch (type) {
    case "InvalidCheck": return "Login check lost: opened in another app's browser, or Discord sent them back to a different browser";
    case "CallbackRouteError": case "OAuthCallbackError": return "Discord refused the login (or was unreachable)";
    case "MissingSecret": case "MissingCSRF": return "Site setting missing (AUTH_SECRET)";
    case "AccessDenied": return "Not allowed in (not in the guild server, or cancelled)";
    default: return type;
  }
}
