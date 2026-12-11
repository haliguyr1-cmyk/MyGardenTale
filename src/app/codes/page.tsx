import { activeCodes } from "@/lib/data";
import { requireViewer } from "@/lib/session";
import { addCode, removeCode } from "@/app/actions";
import { CopyButton } from "@/components/CopyButton";
import { Countdown } from "@/components/Countdown";

export const metadata = { title: "Gift codes" };

/** Active gift codes, posted from the website or the bot (/code in Discord). */
export default async function CodesPage() {
  const viewer = await requireViewer();
  const codes = await activeCodes();
  return (
    <div className="space-y-4">
      <div>
        <h1 className="h1">Gift Codes</h1>
        <p className="text-sm text-muted">Codes disappear from here when they expire. Admins can add them here or with <code>/code</code> in Discord.</p>
      </div>
      {codes.length === 0 && <p className="panel text-sm text-muted">No active codes right now.</p>}
      <ul className="grid gap-3 sm:grid-cols-2">
        {codes.map((c) => (
          <li key={c.id} className="panel space-y-2">
            <div className="flex items-center gap-2">
              <code className="rounded bg-black/40 px-2 py-1 text-lg font-bold tracking-wider text-gold">{c.code}</code>
              <CopyButton text={c.code} />
              {viewer.isAdmin && (
                <form action={removeCode} className="ml-auto"><input type="hidden" name="id" value={c.id} /><button className="btn-danger">Remove</button></form>
              )}
            </div>
            <p className="text-xs text-muted">{c.kind === "cdkey" ? `🔑 Limited CDKEY${c.window ? ` · ${c.window}` : ""}` : "🎁 Gift code"}</p>
            {c.rewards && <p className="text-sm">{c.rewards}</p>}
            <p className="text-xs text-muted">{c.expiresAt ? <>Expires in <Countdown to={c.expiresAt.toISOString()} /></> : "No expiry given"}{c.postedBy ? ` · posted by ${c.postedBy}` : ""}</p>
          </li>
        ))}
      </ul>
      {viewer.isAdmin && (
        <form action={addCode} className="panel flex flex-wrap items-end gap-2">
          <label><span className="label">Code</span><input name="code" required className="field py-1.5" /></label>
          <label className="min-w-48 flex-1"><span className="label">Rewards</span><input name="rewards" className="field py-1.5" placeholder="e.g. 500 gems, 2 seed packs" /></label>
          <label><span className="label">Expires in (hours)</span><input name="hours" type="number" min={0} defaultValue={24} className="field w-28 py-1.5" /></label>
          <button className="btn">Add code</button>
        </form>
      )}
    </div>
  );
}
