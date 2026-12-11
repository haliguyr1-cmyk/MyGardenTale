export type Slot = {
  slot: number;
  label: string;
  kind: "harvest" | "purchase" | "complete" | "cooldown" | "empty";
  target: string | null;
  // From screenshots (/gcomp_scan); the Apps Script webhook doesn't give these.
  flowerId?: number | null;
  state?: "available" | "ongoing" | "cooldown";
  points?: number | null;
  gold?: boolean;
  readyAt?: string | null;
  image?: string | null;
};

const QUEST_KEYWORDS = ["Harvest", "Purchase", "Complete"];
const CODE_TOKEN = /^(\d+\/\d+|\d+|[A-Za-z]\d+|→\d+)$/;

export function parseQuest(raw: string): Omit<Slot, "slot"> {
  const tokens = raw.split(/\s+/).filter(Boolean);
  const i = tokens.findIndex((tok) => QUEST_KEYWORDS.some((k) => k.toLowerCase() === tok.toLowerCase()));
  if (i === -1) return { label: "Cooldown", kind: "cooldown", target: null };
  const kw = QUEST_KEYWORDS.find((k) => k.toLowerCase() === tokens[i].toLowerCase())!;
  const rest = tokens.slice(i + 1);
  let amount: string | null = null, start = 0;
  if (rest[0] && /^\d+$/.test(rest[0])) { amount = rest[0]; start = 1; }
  const desc: string[] = [];
  for (const tok of rest.slice(start)) { if (CODE_TOKEN.test(tok)) break; desc.push(tok); }
  const d = desc.join(" ").trim();
  if (kw === "Harvest") return { label: d ? `Harvest ${d}` : "Harvest", kind: "harvest", target: d || null };
  return { label: [kw, amount, d].filter(Boolean).join(" "), kind: kw.toLowerCase() as "purchase" | "complete", target: null };
}
