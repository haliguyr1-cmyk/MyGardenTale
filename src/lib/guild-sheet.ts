import type ExcelJS from "exceljs";
import type { GuildData, ParsedFlower, SheetPlayer } from "@/db/schema";

/**
 * Reads the guild workbook (QUEENS_GUILD_INFO.xlsx):
 *  - FLOWER LIST   table: COLOUR | VALUE | FLOWER | OWNERS ("S11.Fuk Mi, S16.Jana, …")
 *  - CONTRIBUTION  current roster: ROLE | TOTAL | MEMBER | LEV, then a CONST/COMP pair per day (newest first)
 *  - HIST <MON> <YEAR>  the same daily numbers for past months (some tabs have no ROLE column)
 *  - COMP STATS    blocks per week: date, then RANK | GUILD | ID # | LEVEL | MEMBERS | TOT PTS | AVG PER
 *  - GONE          former members, spread over columns
 * Hand-typed sheets vary, so everything is found by content (headers, "S12.Name" cells, dates), not position.
 */

export function cellText(ws: ExcelJS.Worksheet, row: number, col: number): string {
  const c = ws.getRow(row).getCell(col);
  const v = c.value;
  if (v == null) return "";
  if (v instanceof Date) return v.toISOString().slice(0, 10);
  if (typeof v === "object" && "result" in v) return String(v.result ?? "").trim();
  if (typeof v === "object" && "richText" in v) return v.richText.map((r) => r.text).join("").trim();
  return String(c.text ?? v).trim();
}

/** "16.7k" -> 16700, "12.k" -> 12000, "ZERO" -> 0, "N/A" / "" -> null, "1,200" -> 1200. */
export function parseNum(s: string): number | null {
  const t = s.trim().toLowerCase().replace(/,/g, "");
  if (!t || t === "n/a" || t === "na" || t === "-" || t === "?") return null;
  if (t === "zero") return 0;
  const m = t.match(/^(\d+(?:\.\d*)?)\s*k$/);
  if (m) return Math.round(parseFloat(m[1] || "0") * 1000);
  const n = Number(t);
  return Number.isFinite(n) ? Math.round(n) : null;
}

/** G-Comp cell: "15|192" (quests|points), "172 (10)" (points (quests)), "305" (points), "N/A". */
export function parseComp(s: string): { quests: number | null; points: number | null } | null {
  const t = s.trim();
  if (!t || /^n\/?a$/i.test(t)) return null;
  let m = t.match(/^(\d+)\s*\|\s*(\d+)$/);
  if (m) return { quests: Number(m[1]), points: Number(m[2]) };
  m = t.match(/^(\d+)\s*\((\d+)\)$/);
  if (m) return { points: Number(m[1]), quests: Number(m[2]) };
  const n = parseNum(t);
  return n == null ? null : { quests: null, points: n };
}

/** "S49.1ninu", "S60CameliaJoy", "S1. Rhee", "S.29 RockDoc" -> { server, name }. */
export function parseMember(s: string): SheetPlayer | null {
  const m = s.trim().match(/^[Ss]\s*\.?\s*(\d+)\s*\.?\s*(.+)$/);
  if (!m) return null;
  const name = m[2].trim();
  return name ? { server: Number(m[1]), name } : null;
}

const MONTHS: Record<string, number> = {
  jan: 1, feb: 2, mar: 3, apr: 4, may: 5, jun: 6, jul: 7, aug: 8, sep: 9, oct: 10, nov: 11, dec: 12,
};
const WEEKDAYS: Record<string, number> = { sun: 0, mon: 1, tue: 2, wed: 3, thu: 4, fri: 5, sat: 6 };

const iso = (y: number, m: number, d: number) => `${y}-${String(m).padStart(2, "0")}-${String(d).padStart(2, "0")}`;

/**
 * "Sun. Oct 18", "Tues. June 09", "Sat.Aug 29", "Wed. Sept 31" -> "YYYY-MM-DD".
 * The typed day number is sometimes off ("Wed. Sept 31" is really Wednesday Sept 30), so when a weekday
 * is given, the date is the day with that weekday nearest the typed number (within 3 days).
 * The year: `year` if given (from a tab name like "HIST SEPT 2026"), otherwise the latest year (this one or
 * last) in which that weekday matches and the date isn't in the future.
 */
export function parseDay(text: string, year?: number, today = new Date()): string | null {
  const t = text.toLowerCase().replace(/[.,]/g, " ").replace(/\s+/g, " ").trim();
  const mm = t.match(/(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s+(\d{1,2})(?:\s+(\d{4}))?/);
  if (!mm) return null;
  const month = MONTHS[mm[1]];
  const typed = Number(mm[2]);
  const wd = t.match(/\b(sun|mon|tue|wed|thu|fri|sat)[a-z]*\b/);
  const weekday = wd ? WEEKDAYS[wd[1]] : null;
  const explicitYear = mm[3] ? Number(mm[3]) : year;
  const pick = (y: number): string | null => {
    if (weekday == null) {
      const d = new Date(Date.UTC(y, month - 1, typed));
      return d.getUTCMonth() === month - 1 ? iso(y, month, typed) : null;
    }
    for (const off of [0, -1, 1, -2, 2, -3, 3]) {
      const d = new Date(Date.UTC(y, month - 1, typed + off));
      if (d.getUTCDay() === weekday) return iso(d.getUTCFullYear(), d.getUTCMonth() + 1, d.getUTCDate());
    }
    return null;
  };
  if (explicitYear) return pick(explicitYear);
  const limit = new Date(today.getTime() + 2 * 86_400_000).toISOString().slice(0, 10);
  for (const y of [today.getUTCFullYear(), today.getUTCFullYear() - 1]) {
    const d = pick(y);
    if (d && d <= limit && (weekday == null || d.slice(5, 7) === String(month).padStart(2, "0"))) return d;
  }
  return pick(today.getUTCFullYear());
}

/** "August 02, 2026" (a full date with year) or null. */
export function parseFullDate(text: string): string | null {
  return /\b\d{4}\b/.test(text) && /[a-z]{3}/i.test(text) ? parseDay(text) : null;
}

const findHeaderRow = (ws: ExcelJS.Worksheet, test: (cells: string[]) => boolean, maxRow = 15) => {
  for (let r = 1; r <= Math.min(ws.rowCount, maxRow); r++) {
    const cells = Array.from({ length: Math.min(ws.columnCount, 40) }, (_, i) => cellText(ws, r, i + 1).toUpperCase());
    if (test(cells)) return { row: r, cells };
  }
  return null;
};

/** FLOWER LIST as a table (COLOUR | VALUE | FLOWER | OWNERS). Returns null if the tab isn't laid out that way. */
export function parseFlowerTable(ws: ExcelJS.Worksheet): ParsedFlower[] | null {
  const head = findHeaderRow(ws, (c) => c.includes("FLOWER") && c.some((x) => x.startsWith("OWNER")));
  if (!head) return null;
  const col = (pred: (x: string) => boolean) => head.cells.findIndex(pred) + 1;
  const cFlower = col((x) => x === "FLOWER"), cOwners = col((x) => x.startsWith("OWNER"));
  const cValue = col((x) => x === "VALUE" || x === "POINTS" || x === "PTS");
  const cColour = col((x) => x === "COLOUR" || x === "COLOR");
  const out = new Map<string, ParsedFlower>();
  for (let r = head.row + 1; r <= ws.rowCount; r++) {
    let name = cellText(ws, r, cFlower);
    if (!name) continue;
    name = name.replace(/\s*\([^)]*only\)\s*$/i, "").trim(); // "Moon, Bright (S1 only)"
    const points = cValue ? parseNum(cellText(ws, r, cValue)) : null;
    const owners: [number, string][] = [];
    for (const piece of cellText(ws, r, cOwners).split(/[,;\n]/)) {
      const p = parseMember(piece);
      if (p) owners.push([p.server, p.name]);
    }
    const key = name.toLowerCase();
    const prev = out.get(key);
    if (prev) {
      prev.owners.push(...owners);
      if (prev.points == null) prev.points = points;
    } else out.set(key, { name, points, trackable: !(cColour && /green/i.test(cellText(ws, r, cColour))), owners });
  }
  return [...out.values()];
}

const ROLES = new Set(["PREZ", "VP", "STEW", "ELITE", "MEMB"]);

/** CONTRIBUTION or a HIST tab: everyone's totals (as of the tab's newest day) and their daily numbers. */
export function parseMemberTab(ws: ExcelJS.Worksheet, year?: number, today = new Date()) {
  const head = findHeaderRow(ws, (c) => c.includes("MEMBER") && c.some((x) => x.startsWith("CONST")));
  if (!head) return null;
  const dateRow = head.row - 1;
  // day columns: a date above a CONST column
  const dayCols: { col: number; day: string }[] = [];
  for (let c = 1; c <= ws.columnCount; c++) {
    const text = cellText(ws, dateRow, c);
    if (!text) continue;
    const day = parseDay(text, year, today);
    if (day && cellText(ws, head.row, c).toUpperCase().startsWith("CONST")) dayCols.push({ col: c, day });
  }
  const newest = dayCols.map((d) => d.day).sort().at(-1) ?? null;
  const members: GuildData["roster"] = [];
  const days: GuildData["days"] = [];
  for (let r = head.row + 1; r <= ws.rowCount; r++) {
    // the member cell is the one that looks like "S12.Name" (header positions drift between tabs)
    let mc = 0;
    for (let c = 1; c <= Math.min(6, ws.columnCount); c++) if (parseMember(cellText(ws, r, c))) { mc = c; break; }
    if (!mc) continue;
    const p = parseMember(cellText(ws, r, mc))!;
    const roleText = mc >= 3 ? cellText(ws, r, mc - 2).toUpperCase() : "";
    members.push({
      ...p,
      role: ROLES.has(roleText) ? roleText : null,
      contribution: mc >= 2 ? parseNum(cellText(ws, r, mc - 1)) : null,
      level: parseNum(cellText(ws, r, mc + 1)),
    });
    for (const { col, day } of dayCols) {
      const construction = parseNum(cellText(ws, r, col));
      const comp = parseComp(cellText(ws, r, col + 1));
      if (construction == null && !comp) continue;
      days.push({ ...p, day, construction, compQuests: comp?.quests ?? null, compPoints: comp?.points ?? null });
    }
  }
  return { newest, members, days };
}

/** COMP STATS: a block per week (a date, then up to 5 ranked guilds). Only the left-hand blocks are read. */
export function parseCompStats(ws: ExcelJS.Worksheet): GuildData["weeks"] {
  const weeks: GuildData["weeks"] = [];
  let week: string | null = null;
  let cols: Record<string, number> | null = null;
  for (let r = 1; r <= ws.rowCount; r++) {
    const left = Array.from({ length: 9 }, (_, i) => cellText(ws, r, i + 1));
    const date = left.map(parseFullDate).find(Boolean);
    if (date) { week = date; cols = null; continue; }
    const upper = left.map((x) => x.toUpperCase());
    if (upper.includes("RANK") && upper.includes("GUILD")) {
      cols = {};
      upper.forEach((h, i) => { if (h) cols![h.replace(/\s+/g, " ")] = i + 1; });
      continue;
    }
    if (!week || !cols) continue;
    const rank = parseNum(cellText(ws, r, cols["RANK"]));
    const guild = cellText(ws, r, cols["GUILD"]);
    if (rank == null || !guild) continue;
    const get = (...names: string[]) => { const c = names.map((n) => cols![n]).find(Boolean); return c ? cellText(ws, r, c) : ""; };
    weeks.push({
      week, rank, guild,
      guildCode: get("ID #", "ID#", "ID").replace(/\.0$/, "") || null,
      level: parseNum(get("LEVEL")),
      members: get("MEMBERS") || null,
      points: parseNum(get("TOT PTS", "TOTAL", "POINTS")),
      avgPoints: parseNum(get("AVG PER", "AVG")),
    });
  }
  return weeks;
}

/** GONE: every "S12.Name" cell anywhere on the tab. */
export function parseGone(ws: ExcelJS.Worksheet): SheetPlayer[] {
  const out: SheetPlayer[] = [];
  for (let r = 1; r <= ws.rowCount; r++) {
    for (let c = 1; c <= ws.columnCount; c++) {
      const p = parseMember(cellText(ws, r, c));
      if (p) out.push(p);
    }
  }
  return out;
}

/** Everything guild-related in the workbook; null if it has none of these tabs. */
export function parseGuildWorkbook(wb: ExcelJS.Workbook, today = new Date()): GuildData | null {
  const data: GuildData = { roster: [], rosterDay: null, snapshots: [], days: [], weeks: [], gone: [] };
  let found = false;
  for (const ws of wb.worksheets) {
    const tab = ws.name.trim().toUpperCase();
    if (tab === "CONTRIBUTION" || tab.startsWith("HIST")) {
      const year = Number(tab.match(/\b(20\d\d)\b/)?.[1]) || undefined;
      const res = parseMemberTab(ws, year, today);
      if (!res) continue;
      found = true;
      if (tab === "CONTRIBUTION") { data.roster = res.members; data.rosterDay = res.newest; }
      if (res.newest) data.snapshots.push(...res.members.map((m) => ({ ...m, day: res.newest! })));
      data.days.push(...res.days);
    } else if (tab === "COMP STATS") {
      data.weeks.push(...parseCompStats(ws));
      found = true;
    } else if (tab === "GONE" || tab === "FORMER" || tab === "LEFT") {
      data.gone.push(...parseGone(ws));
      found = true;
    }
  }
  return found ? data : null;
}
