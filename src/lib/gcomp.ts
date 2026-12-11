import "server-only";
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

export async function fetchBoard(): Promise<{ slots: Slot[]; error?: string; configured: boolean }> {
  const url = await getSetting<string>("gcompWebhook");
  if (!url) return { slots: [], configured: false };
  try {
    const res = await fetch(url, { cache: "no-store", redirect: "follow", signal: AbortSignal.timeout(20_000) });
    const data = await res.json() as { status?: string; slots?: { slot?: unknown; flower?: unknown; type?: unknown }[]; message?: string };
    if (data.status !== "ok") return { slots: [], configured: true, error: data.message ?? "The board webhook didn't answer ok." };
    const slots = (data.slots ?? []).map((s) => {
      const slot = slotNumber(s?.slot);
      const flower = String(s?.flower ?? "").trim();
      const type = String(s?.type ?? "").trim().toLowerCase();
      if (!flower) return { slot, label: type === "cooldown" ? "Cooldown" : "(empty)", kind: type === "cooldown" ? "cooldown" : "empty", target: null } as Slot;
      return { slot, ...parseQuest(flower) };
    }).filter((s) => s.slot > 0).sort((a, b) => a.slot - b.slot);
    return { slots, configured: true };
  } catch (e) {
    return { slots: [], configured: true, error: `Couldn't read the board: ${e instanceof Error ? e.message : e}` };
  }
}
