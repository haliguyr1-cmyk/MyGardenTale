import ExcelJS from "exceljs";
import type { ParsedFlower } from "@/db/schema";
import { POINT_TIERS, tierOf } from "./names";

/**
 * Reads the guild's flower workbook (the old Google Sheet layout), the same rules as the bot's
 * flower_sheet_parser.py:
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

export async function parseWorkbook(data: ArrayBuffer | Buffer): Promise<ParsedFlower[]> {
  const wb = new ExcelJS.Workbook();
  await wb.xlsx.load(data as ArrayBuffer);
  return parseWorkbookSheets(wb);
}

export type ExportFlower = {
  name: string;
  points: number | null;
  trackable: boolean;
  rarity: string | null;
  owners: { server: number; name: string }[];
};

/** Writes the same layout the parser reads, plus a plain "TABLE" tab for sorting and filtering. */
export async function buildWorkbook(list: ExportFlower[]): Promise<Buffer> {
  const wb = new ExcelJS.Workbook();
  wb.creator = "My Garden Tale bot";
  const byName = (a: ExportFlower, b: ExportFlower) => a.name.localeCompare(b.name);
  const ownerLine = (o: { server: number; name: string }) => `S${o.server}.${o.name}`;
  const bold = (ws: ExcelJS.Worksheet, row: number) => { ws.getRow(row).getCell(2).font = { bold: true }; };

  for (const pts of POINT_TIERS) {
    const tier = list.filter((f) => f.trackable && f.points === pts).sort(byName);
    if (!tier.length) continue;
    const ws = wb.addWorksheet(`FLOWER LIST ${pts}`);
    ws.getColumn(2).width = 40;
    let r = 1;
    ws.getCell(r, 2).value = `FLOWER + OWNER [${pts} GC PTS]`; bold(ws, r++);
    for (const f of tier.filter((x) => x.owners.length)) {
      ws.getCell(r++, 2).value = f.name;
      for (const o of f.owners) ws.getCell(r++, 2).value = ownerLine(o);
      r++;
    }
    r++;
    ws.getCell(r, 2).value = `FLOWER NO OWNER [${pts} GC PTS]`; bold(ws, r++);
    for (const f of tier.filter((x) => !x.owners.length)) ws.getCell(r++, 2).value = f.name;
  }

  const unknown = list.filter((f) => f.trackable && (f.points == null || !POINT_TIERS.includes(f.points as 30))).sort(byName);
  if (unknown.length) {
    const ws = wb.addWorksheet("UNKNOWN PTS");
    ws.getColumn(2).width = 40;
    let r = 1;
    const owned = unknown.filter((x) => x.owners.length);
    if (owned.length) {
      ws.getCell(r, 2).value = "FLOWER GC PTS UNKNOWN"; bold(ws, r++);
      for (const f of owned) {
        ws.getCell(r++, 2).value = f.name;
        for (const o of f.owners) ws.getCell(r++, 2).value = ownerLine(o);
        r++;
      }
      r++;
    }
    const none = unknown.filter((x) => !x.owners.length);
    if (none.length) {
      ws.getCell(r, 2).value = "FLOWER GC PTS UNKNOWN"; bold(ws, r++);
      ws.getCell(r++, 2).value = "NO OWNER";
      for (const f of none) ws.getCell(r++, 2).value = f.name;
    }
  }

  const greens = list.filter((f) => !f.trackable).sort(byName);
  if (greens.length) {
    const ws = wb.addWorksheet("GREENS");
    ws.getColumn(1).width = 40;
    greens.forEach((f, i) => { ws.getCell(i + 1, 1).value = f.name; });
  }

  const table = wb.addWorksheet("TABLE");
  table.columns = [
    { header: "Flower", key: "flower", width: 34 },
    { header: "GC points", key: "points", width: 10 },
    { header: "Tier", key: "tier", width: 14 },
    { header: "Rarity", key: "rarity", width: 12 },
    { header: "Server", key: "server", width: 8 },
    { header: "Owner", key: "owner", width: 24 },
  ];
  table.getRow(1).font = { bold: true };
  table.views = [{ state: "frozen", ySplit: 1 }];
  for (const f of [...list].sort(byName)) {
    const base = { flower: f.name, points: f.points ?? "", tier: f.trackable ? tierOf(f.points).label : "Green", rarity: f.rarity ?? "" };
    if (!f.owners.length) table.addRow({ ...base, server: "", owner: "" });
    for (const o of f.owners) table.addRow({ ...base, server: o.server, owner: o.name });
  }
  table.autoFilter = { from: "A1", to: "F1" };

  return Buffer.from(await wb.xlsx.writeBuffer());
}
