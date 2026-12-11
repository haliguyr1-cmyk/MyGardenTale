import Link from "next/link";
import { requireViewer } from "@/lib/session";
import { compHistory, formerMembers, GUILD_NAME, ROLE_LABEL, roster } from "@/lib/guild";

export const metadata = { title: "Guild" };

const fmt = (n: number | null | undefined) => (n == null ? "–" : n >= 10_000 ? `${(n / 1000).toFixed(1)}k` : n.toLocaleString("en-CA"));
const day = (d: string | null) => (d ? new Date(d + "T12:00:00Z").toLocaleDateString("en-CA", { month: "short", day: "numeric", timeZone: "UTC" }) : "");

type Sort = "role" | "contribution" | "level" | "construction" | "comp";

/** The guild from the sheet: roster with contribution, construction and G-Comp; weekly results; former members. */
export default async function GuildPage({ searchParams }: PageProps<"/guild">) {
  await requireViewer();
  const sp = await searchParams;
  const tab = sp.tab === "comp" ? "comp" : sp.tab === "former" ? "former" : "members";
  const sort = (["contribution", "level", "construction", "comp"].includes(String(sp.sort)) ? sp.sort : "role") as Sort;
  const tabLink = (v: string, label: string) => (
    <Link href={`/guild?tab=${v}`} className={`rounded-md px-3 py-1.5 text-sm ${tab === v ? "bg-accent font-semibold text-black" : "bg-white/5 hover:bg-white/10"}`}>{label}</Link>
  );

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-2">
        <h1 className="h1">{GUILD_NAME}</h1>
        <Link href="/players?scope=all" className="text-sm text-muted hover:text-parchment">All flower owners →</Link>
      </div>
      <div className="flex flex-wrap gap-2">{tabLink("members", "Members")}{tabLink("comp", "G-Comp results")}{tabLink("former", "Former members")}</div>
      {tab === "members" && <Members sort={sort} />}
      {tab === "comp" && <Comp />}
      {tab === "former" && <Former />}
    </div>
  );
}

async function Members({ sort }: { sort: Sort }) {
  const { members, lastDay } = await roster();
  if (!members.length) return <p className="panel text-sm text-muted">No roster yet. Upload the guild sheet (with its CONTRIBUTION tab) on the Admin page.</p>;
  const sorted = sort === "role" ? members : [...members].sort((a, b) => {
    const v = (m: typeof a) => (sort === "contribution" ? m.contribution : sort === "level" ? m.level : sort === "construction" ? m.construction7 : m.compPoints) ?? -1;
    return v(b) - v(a);
  });
  const th = (key: Sort, label: string, right = true) => (
    <th className={`p-3 ${right ? "text-right" : ""}`}><Link href={`/guild?sort=${key}`} className={sort === key ? "text-gold" : "hover:text-parchment"}>{label}</Link></th>
  );
  const total = members.reduce((s, m) => s + (m.contribution ?? 0), 0);
  return (
    <>
      <p className="text-sm text-muted">{members.length} members · {fmt(total)} total contribution{lastDay ? ` · numbers up to ${day(lastDay)}` : ""}. Click a heading to sort.</p>
      <div className="panel overflow-x-auto p-0">
        <table className="w-full text-sm">
          <thead className="text-left text-xs uppercase text-muted">
            <tr>{th("role", "Role", false)}<th className="p-3">Member</th>{th("level", "Lv")}{th("contribution", "Contribution")}{th("construction", "Construction (last 7 days)")}{th("comp", "G-Comp")}</tr>
          </thead>
          <tbody className="divide-y divide-line">
            {sorted.map((m) => (
              <tr key={m.id} className="hover:bg-white/5">
                <td className="p-3"><span className={`chip text-xs ${m.role === "PREZ" || m.role === "VP" ? "border-gold/70 text-gold" : ""}`}>{ROLE_LABEL[m.role ?? ""] ?? m.role ?? "–"}</span></td>
                <td className="p-3"><Link href={`/players/${m.id}`} className="link font-semibold">{m.name}</Link> <span className="text-xs text-muted">S{m.server}{m.discordId ? " · 🔗" : ""}</span></td>
                <td className="p-3 text-right">{m.level ?? "–"}</td>
                <td className="p-3 text-right">{fmt(m.contribution)}</td>
                <td className="p-3 text-right">{m.construction7}<span className="text-xs text-muted"> · {m.constructionDays}/7 days</span></td>
                <td className="p-3 text-right">{m.compPoints != null ? <>{fmt(m.compPoints)}{m.compQuests != null && <span className="text-xs text-muted"> · {m.compQuests} quests</span>}</> : "–"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="text-xs text-muted">Construction: the member&apos;s last 7 days with a number in the sheet. G-Comp: their latest running total for the week. 🔗 = linked to a Discord account.</p>
    </>
  );
}

async function Comp() {
  const weeks = await compHistory();
  if (!weeks.length) return <p className="panel text-sm text-muted">No G-Comp results yet. Upload the guild sheet (with its COMP STATS tab) on the Admin page.</p>;
  const ours = weeks.filter((w) => w.ours);
  const wins = ours.filter((w) => w.ours!.rank === 1).length;
  return (
    <>
      <div className="panel flex flex-wrap gap-x-8 gap-y-2 text-sm">
        <span><b className="text-gold">{weeks.length}</b> weeks recorded</span>
        <span><b className="text-gold">{wins}</b> first places</span>
        {ours.length > 0 && <span>Average rank <b className="text-gold">{(ours.reduce((s, w) => s + (w.ours!.rank ?? 0), 0) / ours.length).toFixed(1)}</b></span>}
        {ours.length > 0 && <span>Best week <b className="text-gold">{fmt(Math.max(...ours.map((w) => w.ours!.points ?? 0)))}</b> pts</span>}
      </div>
      <div className="grid gap-3 md:grid-cols-2">
        {weeks.map((w) => (
          <section key={w.week} className="panel space-y-2">
            <div className="flex items-center justify-between">
              <h2 className="h2 text-base">Week ending {day(w.week)}</h2>
              {w.ours && <span className={`chip ${w.ours.rank === 1 ? "border-gold text-gold" : ""}`}>{GUILD_NAME} #{w.ours.rank}</span>}
            </div>
            <table className="w-full text-sm">
              <thead className="text-left text-xs uppercase text-muted"><tr><th>#</th><th>Guild</th><th className="text-right">Lv</th><th className="text-right">Members</th><th className="text-right">Points</th><th className="text-right">Avg</th></tr></thead>
              <tbody>
                {w.list.map((g) => (
                  <tr key={g.guild} className={g === w.ours ? "font-semibold text-gold" : ""}>
                    <td>{g.rank}</td><td>{g.guild}</td><td className="text-right">{g.level ?? ""}</td><td className="text-right">{g.members ?? ""}</td>
                    <td className="text-right">{fmt(g.points)}</td><td className="text-right">{fmt(g.avgPoints)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
        ))}
      </div>
    </>
  );
}

async function Former() {
  const gone = await formerMembers();
  if (!gone.length) return <p className="panel text-sm text-muted">No former members recorded.</p>;
  return (
    <div className="panel">
      <p className="mb-2 text-sm text-muted">{gone.length} players who have left the guild (from the GONE tab, or no longer on the roster).</p>
      <ul className="flex flex-wrap gap-1.5">
        {gone.map((p) => <li key={p.id}><Link href={`/players/${p.id}`} className="chip hover:border-accent">S{p.server}.{p.name}</Link></li>)}
      </ul>
    </div>
  );
}
