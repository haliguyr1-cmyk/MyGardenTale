import ExcelJS from "exceljs";
import type { GuildData, ParsedFlower } from "@/db/schema";
import { tierOf } from "./names";
import { parseFlowerTable, parseGuildWorkbook } from "./guild-sheet";

/**
 * Reads the guild's flower workbook. Two layouts:
 *  - the current one: a "FLOWER LIST" table (COLOUR | VALUE | FLOWER | OWNERS), see guild-sheet.ts;
 *  - the older one, the same rules as the bot's old flower_sheet_parser.py:
 *  - "FLOWER LIST …" tabs: column B, sections headed "FLOWER NO OWNER [30 GC PTS]" / "FLOWER + OWNER [30 GC PTS]".
 *    In an owner section a flower row is followed by "S<server>.<name>" rows; a blank row ends the flower.
 *  - "UNKNOWN PTS": header "FLOWER GC PTS UNKNOWN"; a "NO OWNER" line right under it starts a no-owner list.
 *  - "GREENS": column A, plain names, not point-tracked.
 * Every other tab (including the export's "TABLE" tab) is ignored.
 */
const HEADER_RE = /^FLOWER\s+(NO OWNER|\+\s*OWNER)\s*\[\s*(\d+)\s*GC\s*PTS\s*\]$/i;
const UNKNOWN_HEADER_RE = /^FLOWER\s+GC\s+PTS\s+UNKNOWN$/i;
const NO_OWNER_RE = /^NO\s+OWNER$/i;
const OWNER_RE = /^[Ss](\d+)\.\s*(.+)$/;

function cellText(ws: ExcelJS.Worksheet, row: number, col: number): string {
  const c = ws.getRow(row).getCell(col);
  const v = c.value;
  if (v == null) return "";
  if (typeof v === "object" && "result" in v) return String(v.result ?? "").trim();
  return (c.text ?? String(v)).trim();
}

export function parseWorkbookSheets(wb: ExcelJS.Workbook): ParsedFlower[] {
  const out = new Map<string, ParsedFlower>();
  const get = (name: string, points: number | null, trackable = true) => {
    const key = `${name.toLowerCase()}|${points}`;
    let f = out.get(key);
    if (!f) out.set(key, (f = { name, points, trackable, owners: [] }));
    return f;
  };

  for (const ws of wb.worksheets) {
    const tab = ws.name.trim().toUpperCase();
    const last = ws.rowCount;
    if (tab.startsWith("FLOWER LIST")) {
      const table = parseFlowerTable(ws);
      if (table) {
        for (const f of table) {
          const into = get(f.name, f.points, f.trackable);
          into.owners.push(...f.owners);
        }
        continue;
      }
      let section: "no" | "own" | null = null, points: number | null = null, current: ParsedFlower | null = null;
      for (let r = 1; r <= last; r++) {
        const text = cellText(ws, r, 2);
        if (!text) { current = null; continue; }
        const h = HEADER_RE.exec(text);
        if (h) { section = /NO OWNER/i.test(h[1]) ? "no" : "own"; points = Number(h[2]); current = null; continue; }
        if (section === "no") { get(text, points); continue; }
        if (section === "own") {
          const o = OWNER_RE.exec(text);
          if (o && current) current.owners.push([Number(o[1]), o[2].trim()]);
          else current = get(text, points);
        }
      }
    } else if (tab === "UNKNOWN PTS") {
      let section: "no" | "own" | null = null, current: ParsedFlower | null = null, checkNext = false;
      for (let r = 1; r <= last; r++) {
        const text = cellText(ws, r, 2);
        if (!text) { current = null; checkNext = false; continue; }
        if (UNKNOWN_HEADER_RE.test(text)) { section = "own"; current = null; checkNext = true; continue; }
        if (checkNext) {
          checkNext = false;
          if (NO_OWNER_RE.test(text)) { section = "no"; continue; }
        }
        if (section === "no") { get(text, null); continue; }
        if (section === "own") {
          const o = OWNER_RE.exec(text);
          if (o && current) current.owners.push([Number(o[1]), o[2].trim()]);
          else current = get(text, null);
        }
      }
    } else if (tab === "GREENS") {
      for (let r = 1; r <= last; r++) {
        const text = cellText(ws, r, 1);
        if (text) get(text, null, false);
      }
    }
  }
  return [...out.values()];
}

/** Flowers and (when the workbook has those tabs) guild data: roster, history, G-Comp weeks, former members. */
export async function parseWorkbook(data: ArrayBuffer | Buffer): Promise<{ flowers: ParsedFlower[]; guild: GuildData | null }> {
  const wb = new ExcelJS.Workbook();
  await wb.xlsx.load(data as ArrayBuffer);
  return { flowers: parseWorkbookSheets(wb), guild: parseGuildWorkbook(wb) };
}

export type ExportFlower = {
  name: string; // as the sheet writes it ("Abutilon, Amethyst") when we know that spelling
  points: number | null;
  trackable: boolean;
  rarity: string | null;
  owners: { server: number; name: string }[];
};

export type ExportGuild = {
  members: { role: string | null; contribution: number | null; server: number; name: string; level: number | null }[];
  weeks: GuildData["weeks"];
};

const argb = (hex: string) => "FF" + hex.replace("#", "").toUpperCase();

/**
 * The guild sheet's own layout, so a download can be edited and uploaded again:
 * FLOWER LIST (COLOUR | VALUE | FLOWER | OWNERS), MEMBERS (the roster) and COMP STATS (weekly results).
 */
export async function buildWorkbook(list: ExportFlower[], guild?: ExportGuild): Promise<Buffer> {
  const wb = new ExcelJS.Workbook();
  wb.creator = "My Garden Tale bot";
  const ws = wb.addWorksheet("FLOWER LIST");
  ws.columns = [
    { header: "COLOUR", key: "colour", width: 9 },
    { header: "VALUE", key: "value", width: 8 },
    { header: "FLOWER", key: "flower", width: 34 },
    { header: "OWNERS", key: "owners", width: 120 },
  ];
  ws.getRow(1).font = { bold: true };
  ws.views = [{ state: "frozen", ySplit: 1 }];
  for (const f of [...list].sort((a, b) => a.name.localeCompare(b.name))) {
    const row = ws.addRow({
      colour: f.trackable ? "" : "GREEN", value: f.points ?? "", flower: f.name,
      owners: f.owners.map((o) => `S${o.server}.${o.name}`).join(", "),
    });
    const colour = f.trackable ? (f.points != null ? tierOf(f.points).color : null) : "#6F9A5F";
    if (colour) row.getCell(1).fill = { type: "pattern", pattern: "solid", fgColor: { argb: argb(colour) } };
  }
  ws.autoFilter = { from: "A1", to: "D1" };

  if (guild?.members.length) {
    const m = wb.addWorksheet("MEMBERS");
    m.columns = [
      { header: "ROLE", key: "role", width: 8 }, { header: "TOTAL", key: "total", width: 10 },
      { header: "MEMBER", key: "member", width: 26 }, { header: "LEV", key: "level", width: 6 },
    ];
    m.getRow(1).font = { bold: true };
    for (const p of guild.members) m.addRow({ role: p.role ?? "", total: p.contribution ?? "", member: `S${p.server}.${p.name}`, level: p.level ?? "" });
  }
  if (guild?.weeks.length) {
    const c = wb.addWorksheet("COMP STATS");
    let r = 1;
    const byWeek = new Map<string, GuildData["weeks"]>();
    for (const w of guild.weeks) byWeek.set(w.week, [...(byWeek.get(w.week) ?? []), w]);
    for (const [week, rows] of [...byWeek.entries()].sort()) {
      const d = new Date(week + "T12:00:00Z");
      c.getCell(r++, 2).value = d.toLocaleDateString("en-US", { month: "long", day: "2-digit", year: "numeric", timeZone: "UTC" });
      ["RANK", "GUILD", "ID #", "LEVEL", "MEMBERS", "TOT PTS", "AVG PER"].forEach((h, i) => { c.getCell(r, i + 2).value = h; });
      c.getRow(r++).font = { bold: true };
      for (const w of rows.sort((a, b) => (a.rank ?? 99) - (b.rank ?? 99))) {
        [w.rank, w.guild, w.guildCode, w.level, w.members, w.points, w.avgPoints].forEach((v, i) => { c.getCell(r, i + 2).value = v ?? ""; });
        r++;
      }
      r++;
    }
  }
  return Buffer.from(await wb.xlsx.writeBuffer());
}
