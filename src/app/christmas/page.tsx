import { eq } from "drizzle-orm";
import { db, t } from "@/db";
import { requireViewer } from "@/lib/session";
import { christmasYear, getWall, WISH_MAX } from "@/lib/christmas";
import { GUILD_NAME, ROLE_LABEL, ROLE_ORDER } from "@/lib/guild";
import { AdventCalendar, ChristmasCountdown, Snow, WishBox } from "@/components/Christmas";
import { SubmitButton } from "@/components/SubmitButton";
import { postWish, removeWish } from "@/app/actions";

export const metadata = { title: "Christmas" };

const ORNAMENTS = ["bg-red-700/80 border-red-300/50", "bg-gold/80 text-black border-yellow-100/50", "bg-sky-800/80 border-sky-300/50", "bg-accent/80 text-black border-pink-100/50", "bg-emerald-800/80 border-emerald-300/50"];

/** Queens Christmas: countdown, advent calendar, the guild's tree and a card wall for holiday notes. */
export default async function ChristmasPage() {
  const viewer = await requireViewer();
  const year = christmasYear();
  const [wall, members] = await Promise.all([
    getWall(year),
    db.select({ name: t.players.name, server: t.players.server, role: t.players.role }).from(t.players)
      .where(eq(t.players.guildStatus, "member")).catch(() => []),
  ]);
  const mine = wall.find((w) => w.discordId === viewer.session.discordId);
  const sorted = [...members].sort((a, b) => ROLE_ORDER.indexOf(a.role ?? "MEMB") - ROLE_ORDER.indexOf(b.role ?? "MEMB") || a.name.localeCompare(b.name));
  // Lay the names out as a tree: 1, 2, 3, ... ornaments per row.
  const rows: typeof sorted[] = [];
  for (let i = 0, n = 1; i < sorted.length; n++) { rows.push(sorted.slice(i, i + n)); i += n; }

  return (
    <div className="relative">
      <Snow />
      <div className="relative z-[1] space-y-8">
        <section className="panel relative overflow-hidden border-gold/40 bg-gradient-to-b from-red-950/70 via-card/90 to-emerald-950/60 py-8 text-center">
          <p className="text-3xl">🎄 👑 🎄</p>
          <h1 className="display mt-2 text-3xl text-gold sm:text-5xl">{GUILD_NAME[0] + GUILD_NAME.slice(1).toLowerCase()} Christmas {year}</h1>
          <p className="mx-auto mt-2 max-w-md text-sm text-parchment/85">Snow on the petals, lights on the vines. Merry Christmas from all of us in the garden.</p>
          <div className="mt-6"><ChristmasCountdown year={year} /></div>
        </section>

        <section className="space-y-3">
          <h2 className="h2">🎁 Advent calendar</h2>
          <AdventCalendar year={year} />
        </section>

        {rows.length > 0 && (
          <section className="space-y-3">
            <h2 className="h2">🎄 The {GUILD_NAME} tree</h2>
            <p className="text-sm text-muted">Every member of the guild, hung with care.</p>
            <div className="panel flex flex-col items-center gap-1.5 bg-gradient-to-b from-emerald-950/50 to-card/90 py-6">
              <div className="star text-4xl" aria-hidden>⭐</div>
              {rows.map((row, r) => (
                <div key={r} className="flex flex-wrap justify-center gap-1.5">
                  {row.map((m, i) => (
                    <span key={`${m.server}.${m.name}`} title={`S${m.server} · ${ROLE_LABEL[m.role ?? "MEMB"] ?? "Member"}`}
                      className={`ornament rounded-full border px-2.5 py-0.5 text-xs sm:text-sm ${ORNAMENTS[(r + i) % ORNAMENTS.length]}`}
                      style={{ animationDelay: `${((r * 7 + i * 3) % 10) / 5}s` }}>
                      {m.role === "PREZ" ? "👑 " : m.role === "VP" ? "✨ " : ""}{m.name}
                    </span>
                  ))}
                </div>
              ))}
              <div className="mt-1 h-6 w-10 rounded-sm bg-amber-900" aria-hidden />
            </div>
          </section>
        )}

        <section className="space-y-3">
          <h2 className="h2">💌 Christmas card wall</h2>
          <form action={postWish} className="panel space-y-2">
            <label className="label" htmlFor="text">{mine ? "Your card (posting again replaces it)" : "Write a card for the guild"}</label>
            <WishBox initial={mine?.text ?? ""} max={WISH_MAX} />
            <div className="flex justify-end"><SubmitButton className="btn">{mine ? "Update my card" : "Hang my card 🎄"}</SubmitButton></div>
          </form>
          {wall.length === 0 && <p className="panel text-sm text-muted">No cards yet. Be the first!</p>}
          <ul className="columns-1 gap-3 sm:columns-2 lg:columns-3">
            {wall.map((w, i) => (
              <li key={w.discordId} className={`card-note mb-3 break-inside-avoid rounded-xl border p-4 ${i % 3 === 0 ? "border-red-400/40 bg-red-950/50" : i % 3 === 1 ? "border-emerald-400/40 bg-emerald-950/50" : "border-gold/40 bg-yellow-950/40"}`}>
                <p className="whitespace-pre-wrap text-sm">{w.text}</p>
                <div className="mt-3 flex items-center gap-2 text-xs text-muted">
                  {w.avatarUrl ? <img src={w.avatarUrl} alt="" className="h-5 w-5 rounded-full" /> : <span>🎅</span>}
                  <span className="font-semibold text-parchment/90">{w.name}</span>
                  <span>· {new Date(w.at).toLocaleDateString("en-CA", { month: "short", day: "numeric" })}</span>
                  {(w.discordId === viewer.session.discordId || viewer.isAdmin) && (
                    <form action={removeWish} className="ml-auto">
                      <input type="hidden" name="discordId" value={w.discordId} />
                      <button className="hover:text-red-300" aria-label="Remove card">✕</button>
                    </form>
                  )}
                </div>
              </li>
            ))}
          </ul>
        </section>
      </div>
    </div>
  );
}
