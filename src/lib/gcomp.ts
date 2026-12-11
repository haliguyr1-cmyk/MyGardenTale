import "server-only";
import { asc } from "drizzle-orm";
import { db, t } from "@/db";
import { getSetting } from "./settings";
import { parseQuest, type Slot } from "./gcomp-parse";

export type { Slot };

/**
 * The guild-competition quest board (66 slots), read from the Google Apps Script webhook the
 * Android scanner already uses: GET <url> -> { status: "ok", slots: [{ slot, flower, type }] }.
 * Same label rules as the bot's /gcomp board (bot/mgt/cogs/gcomp_board.py).
 */

const slotNumber = (raw: unknown) => {
  if (typeof raw === "boolean") return 0;
  const n = Number(String(raw ?? "").trim());
  return Number.isFinite(n) ? Math.trunc(n) : 0;
};

export type Board = { slots: Slot[]; error?: string; configured: boolean; source?: "screenshots" | "sheet"; updatedAt?: Date; updatedBy?: string | null };

/** The board scanned from Quest-tab screenshots, if there is one (newest data wins over the sheet). */
async function scannedBoard(): Promise<Board | null> {
  const rows = await db.select().from(t.gcompSlots).orderBy(asc(t.gcompSlots.slot)).catch(() => []);
  if (!rows.length) return null;
  const newest = rows.reduce((a, b) => (a.updatedAt > b.updatedAt ? a : b));
  return {
    configured: true, source: "screenshots", updatedAt: newest.updatedAt, updatedBy: newest.updatedBy,
    slots: rows.map((r) => {
      const label = r.label ?? "Unknown quest";
      const harvest = /^harvest\s+/i.test(label) || r.flowerId != null;
      return {
        slot: r.slot, label, kind: r.state === "cooldown" ? "cooldown" : harvest ? "harvest" : /^purchase/i.test(label) ? "purchase" : "complete",
        target: harvest ? label.replace(/^harvest\s+/i, "") : null, flowerId: r.flowerId,
        state: r.state as Slot["state"], points: r.points, gold: r.gold, readyAt: r.readyAt?.toISOString() ?? null, image: r.image,
      } satisfies Slot;
    }),
  };
}

export async function fetchBoard(): Promise<Board> {
  const scanned = await scannedBoard();
  if (scanned) return scanned;
  const url = await getSetting<string>("gcompWebhook");
  if (!url) return { slots: [], configured: false };
  try {
    const res = await fetch(url, { cache: "no-store", redirect: "follow", signal: AbortSignal.timeout(20_000) });
    const text = await res.text();
    if (text.trimStart().startsWith("<")) {
      return { slots: [], configured: true, error: "The Apps Script link answered with a web page instead of the board (its access isn't set to \"Anyone\", or that deployment has no doGet). Post Quest-tab screenshots with /gcomp_scan instead, or clear the link on the Admin page." };
    }
    const data = JSON.parse(text) as { status?: string; slots?: { slot?: unknown; flower?: unknown; type?: unknown }[]; message?: string };
    if (data.status !== "ok") return { slots: [], configured: true, error: data.message ?? "The board webhook didn't answer ok." };
    const slots = (data.slots ?? []).map((s) => {
      const slot = slotNumber(s?.slot);
      const flower = String(s?.flower ?? "").trim();
      const type = String(s?.type ?? "").trim().toLowerCase();
      if (!flower) return { slot, label: type === "cooldown" ? "Cooldown" : "(empty)", kind: type === "cooldown" ? "cooldown" : "empty", target: null } as Slot;
      return { slot, ...parseQuest(flower) };
    }).filter((s) => s.slot > 0).sort((a, b) => a.slot - b.slot);
    return { slots, configured: true, source: "sheet" };
  } catch (e) {
    return { slots: [], configured: true, error: `Couldn't read the board: ${e instanceof Error ? e.message : e}` };
  }
}
