import Link from "next/link";
import { listPlayers } from "@/lib/data";
import { requireViewer } from "@/lib/session";

export const metadata = { title: "Players" };

/** Everyone who owns flowers, by server. Members only. */
export default async function PlayersPage({ searchParams }: PageProps<"/players">) {
  await requireViewer();
  const sp = await searchParams;
  const q = typeof sp.q === "string" ? sp.q.trim().toLowerCase() : "";
  const scope = sp.scope === "all" ? "all" : "guild";
  const all = await listPlayers();
  const players = all
    .filter((p) => (scope === "all" || p.isMember || p.guildStatus === "member") && (!q || p.name.toLowerCase().includes(q) || (p.discordName ?? "").toLowerCase().includes(q) || `s${p.server}` === q))
    .sort((a, b) => b.points - a.points || b.flowers - a.flowers || a.name.localeCompare(b.name));
  const tab = (v: string, label: string) => (
    <Link href={`/players?scope=${v}${q ? `&q=${encodeURIComponent(q)}` : ""}`}
      className={`rounded-md px-3 py-1.5 text-sm ${scope === v ? "bg-accent font-semibold text-black" : "bg-white/5 hover:bg-white/10"}`}>{label}</Link>
  );
  return (
    <div className="space-y-4">
      <h1 className="h1">Players</h1>
      <div className="flex flex-wrap items-center gap-2">
        {tab("guild", `Our guild (${all.filter((p) => p.isMember || p.guildStatus === "member").length})`)}
        {tab("all", `All owners (${all.length})`)}
        <form className="ml-auto flex gap-2">
          <input type="hidden" name="scope" value={scope} />
          <input name="q" defaultValue={q} placeholder="Name, Discord name or S12" className="field py-1.5" />
          <button className="btn-ghost">Search</button>
        </form>
      </div>
      {scope === "guild" && players.length === 0 && (
        <p className="panel text-sm text-muted">No linked members yet. Members appear here once they link their in-game name on the Me page (or with /link in Discord).</p>
      )}
      <div className="panel overflow-x-auto p-0">
        <table className="w-full text-sm">
          <thead className="text-left text-xs uppercase text-muted">
            <tr><th className="p-3">Player</th><th className="p-3">Server</th><th className="p-3">Discord</th><th className="p-3 text-right">Flowers</th><th className="p-3 text-right">G-Comp pts</th></tr>
          </thead>
          <tbody className="divide-y divide-line">
            {players.map((p) => (
              <tr key={p.id} className="hover:bg-white/5">
                <td className="p-3"><Link href={`/players/${p.id}`} className="link font-semibold">{p.name}</Link></td>
                <td className="p-3">S{p.server}</td>
                <td className="p-3 text-muted">{p.discordName ?? (p.discordId ? "linked" : "")}</td>
                <td className="p-3 text-right">{p.flowers}</td>
                <td className="p-3 text-right">{p.points}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
