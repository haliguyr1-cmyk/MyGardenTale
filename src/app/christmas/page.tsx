import { and, eq } from "drizzle-orm";
import { db, t } from "@/db";
import { requireViewer } from "@/lib/session";
import { getSetting } from "@/lib/settings";
import { christmasYear, type ChristmasChannel } from "@/lib/christmas";
import { GUILD_NAME } from "@/lib/guild";
import { ChristmasCountdown } from "@/components/Christmas";
import { TreeDecorator } from "@/components/TreeDecorator";

export const metadata = { title: "Christmas" };

/** Queens Christmas: open an advent door a day for a new ornament, decorate the tree, save it for the Discord vote. */
export default async function ChristmasPage() {
  const viewer = await requireViewer();
  const year = christmasYear();
  const [channel, [mine]] = await Promise.all([
    getSetting<ChristmasChannel>("christmasChannel"),
    db.select({ status: t.christmasTrees.status, error: t.christmasTrees.error, updatedAt: t.christmasTrees.updatedAt, messageId: t.christmasTrees.messageId, channelId: t.christmasTrees.channelId })
      .from(t.christmasTrees).where(and(eq(t.christmasTrees.year, year), eq(t.christmasTrees.discordId, viewer.session.discordId)))
      .catch(() => []),
  ]);
  const guildId = (process.env.DISCORD_GUILD_ID ?? "").split(",")[0].trim();
  const discord = {
    channel: channel?.name || null,
    channelUrl: channel?.id && guildId ? `https://discord.com/channels/${guildId}/${channel.id}` : null,
    mine: mine ? {
      status: mine.status, error: mine.error, at: mine.updatedAt.toISOString(),
      url: mine.messageId && mine.channelId && guildId ? `https://discord.com/channels/${guildId}/${mine.channelId}/${mine.messageId}` : null,
    } : null,
  };
  const guild = GUILD_NAME[0] + GUILD_NAME.slice(1).toLowerCase();
  return (
    <div className="space-y-6">
      <section className="panel mx-auto max-w-xl overflow-hidden border-gold/40 bg-gradient-to-b from-red-950/70 via-card/90 to-emerald-950/60 py-6 text-center">
        <h1 className="display text-3xl text-gold sm:text-4xl">🎄 {guild} Christmas {year} 🎄</h1>
        <p className="mx-auto mt-2 max-w-md text-sm text-parchment/85">
          Open a door each day for a new ornament, add your name, and tap the tree to hang it. When you&apos;re done,
          post your tree in Discord so everyone can vote!
        </p>
        <div className="mt-5"><ChristmasCountdown year={year} /></div>
      </section>
      <TreeDecorator year={year} guild={guild} discord={discord} />
    </div>
  );
}
