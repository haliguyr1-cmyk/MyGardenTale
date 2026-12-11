import { memberHistory, ROLE_LABEL } from "@/lib/guild";

const short = (d: string) => new Date(d + "T12:00:00Z").toLocaleDateString("en-CA", { month: "short", day: "numeric", timeZone: "UTC" });
const fmt = (n: number | null | undefined) => (n == null ? "–" : n >= 10_000 ? `${(n / 1000).toFixed(1)}k` : n.toLocaleString("en-CA"));

/** Bars that scale to the biggest value; each has a tooltip with the exact number. */
function Bars({ items, color }: { items: { label: string; value: number | null }[]; color: string }) {
  const max = Math.max(1, ...items.map((i) => i.value ?? 0));
  return (
    <div className="flex h-28 items-end gap-[3px]" role="img" aria-label={items.map((i) => `${i.label}: ${i.value ?? "no data"}`).join(", ")}>
      {items.map((i) => (
        <div key={i.label} className="group relative flex h-full flex-1 items-end" title={`${i.label}: ${i.value ?? "no data"}`}>
          <div className="w-full rounded-t-sm" style={{ height: `${((i.value ?? 0) / max) * 100}%`, minHeight: i.value ? 2 : 0, background: color, opacity: i.value == null ? 0.2 : 1 }} />
        </div>
      ))}
    </div>
  );
}

export async function MemberHistory({ player }: { player: { id: number; role: string | null; level: number | null; contribution: number | null; guildStatus: string | null; statsDay: string | null } }) {
  const h = await memberHistory(player.id);
  if (!player.guildStatus && !h.days.length) return null;
  const last30 = h.days.slice(-30);
  const weeks = h.weekly.slice(-16);
  return (
    <section className="panel space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="h2">Guild</h2>
        {player.guildStatus === "gone" && <span className="chip text-xs">Former member</span>}
        {player.role && <span className="chip text-xs">{ROLE_LABEL[player.role] ?? player.role}</span>}
        {player.level != null && <span className="chip text-xs">Level {player.level}</span>}
        {player.contribution != null && <span className="chip text-xs">{fmt(player.contribution)} contribution</span>}
        {player.statsDay && <span className="text-xs text-muted">as of {short(String(player.statsDay))}</span>}
      </div>
      {weeks.length > 0 && (
        <div>
          <div className="label">G-Comp points per week</div>
          <Bars items={weeks.map((w) => ({ label: `Week to ${short(w.week)}: ${w.points} pts${w.quests != null ? `, ${w.quests} quests` : ""}`, value: w.points }))} color="var(--gold)" />
          <div className="mt-1 flex justify-between text-[11px] text-muted"><span>{short(weeks[0].week)}</span><span>{short(weeks.at(-1)!.week)}</span></div>
        </div>
      )}
      {last30.length > 0 && (
        <div>
          <div className="label">Construction, last {last30.length} days recorded</div>
          <Bars items={last30.map((d) => ({ label: `${short(String(d.day))}: ${d.construction ?? "no data"}`, value: d.construction }))} color="var(--moss)" />
          <div className="mt-1 flex justify-between text-[11px] text-muted"><span>{short(String(last30[0].day))}</span><span>{short(String(last30.at(-1)!.day))}</span></div>
        </div>
      )}
      {h.snapshots.length > 1 && (
        <div>
          <div className="label">Contribution and level by month</div>
          <table className="text-sm">
            <tbody>
              {h.snapshots.map((s) => (
                <tr key={String(s.day)}><td className="pr-4 text-muted">{short(String(s.day))}</td><td className="pr-4 text-right">{fmt(s.contribution)}</td><td className="text-muted">Lv {s.level ?? "–"}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
