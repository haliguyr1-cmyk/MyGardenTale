import "server-only";
import { asc, desc, ne } from "drizzle-orm";
import { db, t } from "@/db";
import type { Slot } from "./gcomp-parse";

export type { Slot };

/**
 * The guild-competition quest board (66 slots). Admins and moderators post Quest-tab screenshots with
 * /gcomp_scan in Discord or on the G-Comp page; the bot reads them and stores the board here (gcomp_slots).
 */

export type Board = { slots: Slot[]; error?: string; configured: boolean; source?: "screenshots"; updatedAt?: Date; updatedBy?: string | null };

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

/** The board, rebuilt from the latest Quest-tab screenshots (/gcomp_scan in Discord). */
export async function fetchBoard(): Promise<Board> {
  return (await scannedBoard()) ?? { slots: [], configured: false };
}

/** Screenshots per board posted on the website (8 cover all 66 slots). */
export const MAX_GCOMP_SHOTS = 10;

/** The newest batch of screenshots posted on the website, to show whether the bot has read it yet. */
export async function latestGcompBatch() {
  const [b] = await db.select().from(t.gcompBatches).where(ne(t.gcompBatches.status, "open"))
    .orderBy(desc(t.gcompBatches.createdAt)).limit(1).catch(() => []);
  return b ?? null;
}
