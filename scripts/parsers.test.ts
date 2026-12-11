import { test } from "node:test";
import assert from "node:assert/strict";
import ExcelJS from "exceljs";
import { parseWorkbook, parseWorkbookSheets, buildWorkbook } from "../src/lib/excel";
import { canonicalKey, displayName, normalizePlayer, slugify } from "../src/lib/names";
import { parseFlowerPage, cleanValue, flowerListTitles } from "../src/lib/wiki-parse";
import { parseQuest } from "../src/lib/gcomp-parse";

/** A workbook laid out like the guild's Google Sheet (names in column B, owners as S<server>.<name>). */
function sheetLikeWorkbook() {
  const wb = new ExcelJS.Workbook();
  const list = wb.addWorksheet("FLOWER LIST 28|30");
  const colB = (ws: ExcelJS.Worksheet, rows: (string | null)[]) => rows.forEach((v, i) => { if (v != null) ws.getCell(i + 1, 2).value = v; });
  colB(list, [
    "FLOWER NO OWNER [30 GC PTS]", "Moon, Peach", "Zephyra Elegans", null,
    "FLOWER + OWNER [30 GC PTS]", "Amethyst Abutilon", "S12.Rosie", "s4. Curb Stomp X", null,
    "Daisy", "S1.Bee", null,
    "FLOWER + OWNER [28 GC PTS]", "Apricot Moon", "S12.Rosie", null,
  ]);
  const unknown = wb.addWorksheet("UNKNOWN PTS");
  colB(unknown, [
    "FLOWER GC PTS UNKNOWN", "Mystery Rose", "S7.Ann", null,
    "FLOWER GC PTS UNKNOWN", "NO OWNER", "Lonely Lily", "Quiet Iris", null,
  ]);
  const greens = wb.addWorksheet("GREENS");
  greens.getCell(1, 1).value = "Blue Leaf Sago Palm";
  wb.addWorksheet("CONTRIBUTION").getCell(1, 2).value = "FLOWER + OWNER [99 GC PTS]"; // ignored tab
  return wb;
}

test("reads the sheet layout: tiers, owners, unknown points and greens", () => {
  const parsed = parseWorkbookSheets(sheetLikeWorkbook());
  const by = (n: string) => parsed.find((p) => p.name === n)!;
  assert.equal(parsed.length, 9);
  assert.deepEqual(by("Moon, Peach"), { name: "Moon, Peach", points: 30, trackable: true, owners: [] });
  assert.deepEqual(by("Amethyst Abutilon").owners, [[12, "Rosie"], [4, "Curb Stomp X"]]);
  assert.equal(by("Daisy").owners.length, 1);
  assert.equal(by("Apricot Moon").points, 28);
  assert.deepEqual(by("Mystery Rose"), { name: "Mystery Rose", points: null, trackable: true, owners: [[7, "Ann"]] });
  assert.equal(by("Quiet Iris").points, null);
  assert.equal(by("Blue Leaf Sago Palm").trackable, false);
});

test("the Excel download uses the sheet layout and reads back in with the same flowers, points and owners", async () => {
  const original = parseWorkbookSheets(sheetLikeWorkbook());
  const buf = await buildWorkbook(original.map((p) => ({
    name: p.name, points: p.points, trackable: p.trackable, rarity: null,
    owners: p.owners.map(([server, name]) => ({ server, name })),
  })));
  const back = (await parseWorkbook(buf)).flowers;
  const norm = (xs: typeof original) => xs.map((x) => ({ ...x, owners: [...x.owners].sort() })).sort((a, b) => a.name.localeCompare(b.name));
  assert.deepEqual(norm(back), norm(original));
  const wb = new ExcelJS.Workbook();
  await wb.xlsx.load(buf as unknown as ArrayBuffer);
  const list = wb.getWorksheet("FLOWER LIST")!;
  assert.deepEqual([1, 2, 3, 4].map((c) => list.getRow(1).getCell(c).value), ["COLOUR", "VALUE", "FLOWER", "OWNERS"], "the guild sheet's own layout");
});

test("flower names match regardless of word order, commas, case and accents", () => {
  assert.equal(canonicalKey("Moon, Peach"), canonicalKey("peach moon"));
  assert.equal(canonicalKey("Blue-Leaf Sago Palm"), canonicalKey("Blue Leaf Sago Palm"));
  assert.equal(canonicalKey("Blue Baby's Breath"), canonicalKey("blue babys breath"));
  assert.equal(displayName("Moon, Peach"), "Peach Moon");
  assert.equal(slugify("Blue Baby's Breath"), "blue-babys-breath");
  assert.equal(normalizePlayer("S4.Curb Stomp X"), normalizePlayer("curbstompx"));
});

test("reads a DRUID-style flower infobox", () => {
  const text = `{{Flower infobox
|image = AmethystAbutilon.png
|description = Mysterious and noble, it represents the strength and resilience of the heart
|price = 109
|exp = 145
|rarity = [[Purple (rarity)|Purple]]
|vase = [[Emerald Grace]]
|flower_type = Shrub
|flower_season = Summer, Autumn
|light_requirement = Partial Shade
|flower_color = Purple
|source = [[Gift Greenhouse]]<br>Reward for first purchasing [[Soft Red Poppy]], [[Silver Waves]], and [[Cherry Red Dancing Orchid]].
|cultivation_materials = Miticide, Garlic Peel Extract, Alkaline Soil, Glimmer Bottle
}}
'''Amethyst Abutilon''' is a flower.`;
  const f = parseFlowerPage("Amethyst Abutilon", text)!;
  assert.ok(f);
  assert.equal(f.price, 109);
  assert.equal(f.exp, 145);
  assert.equal(f.rarity, "Purple");
  assert.equal(f.vase, "Emerald Grace");
  assert.equal(f.flowerType, "Shrub");
  assert.deepEqual(f.seasons, ["Summer", "Autumn"]);
  assert.equal(f.light, "Partial Shade");
  assert.equal(f.image, "AmethystAbutilon.png");
  assert.match(f.source!, /^Gift Greenhouse, Reward for first purchasing Soft Red Poppy/);
  assert.equal(f.materials, "Miticide, Garlic Peel Extract, Alkaline Soil, Glimmer Bottle");
});

test("tolerates other parameter names, nested templates and [[File:]] images", () => {
  const text = `{{Navbox|x=1}}\n{{Infobox
| Image = [[File:Daisy.png|200px]]
| Rarity = {{Rarity|Blue}}
| Price = 1,200 coins
| Flower Type = Herb
| Season = Spring / Summer
| Light Requirement = Full Sun
| How to Obtain = Shop
}}`;
  const f = parseFlowerPage("Daisy", text)!;
  assert.equal(f.image, "Daisy.png");
  assert.equal(f.rarity, "Blue");
  assert.equal(f.price, 1200);
  assert.deepEqual(f.seasons, ["Spring", "Summer"]);
  assert.equal(f.source, "Shop");
});

test("pages without a flower infobox are skipped", () => {
  assert.equal(parseFlowerPage("Flower Rarity", "Flowers come in several rarities. {{Navbox|flowers}}"), null);
  assert.equal(cleanValue("'''Bold''' and [[Link|text]]<br/>next"), "Bold and text, next");
  assert.deepEqual(flowerListTitles([{ ns: 0, title: "A" }, { ns: 14, title: "Category:X" }, { ns: 0, title: "A" }, { ns: 0, title: "B", exists: false }]), ["A"]);
});

test("G-Comp quest labels match the bot's board", () => {
  assert.deepEqual(parseQuest("30m Harvest 280 Spring Dawn Rosa Banksiae O23 0/280 23"), { label: "Harvest Spring Dawn Rosa Banksiae", kind: "harvest", target: "Spring Dawn Rosa Banksiae" });
  assert.equal(parseQuest("m00s 47 Purchase 5 items from the VIP Shop O15 48 0/5 15").label, "Purchase 5 items from the VIP Shop");
  assert.equal(parseQuest("15m Complete 13 customer orders 0/13 13 →13").label, "Complete 13 customer orders");
  assert.equal(parseQuest("3d 23h 46 49 23 23 47 50").kind, "cooldown");
});

import { parseComp, parseDay, parseMember, parseNum, parseGuildWorkbook, parseFlowerTable } from "../src/lib/guild-sheet";

test("guild sheet values: numbers, G-Comp cells, member names", () => {
  assert.equal(parseNum("16.7k"), 16700);
  assert.equal(parseNum("12.k"), 12000);
  assert.equal(parseNum("ZERO"), 0);
  assert.equal(parseNum("N/A"), null);
  assert.deepEqual(parseComp("15|192"), { quests: 15, points: 192 });
  assert.deepEqual(parseComp("172 (10)"), { points: 172, quests: 10 });
  assert.deepEqual(parseComp("305"), { quests: null, points: 305 });
  assert.equal(parseComp("N/A"), null);
  assert.deepEqual(parseMember("S49.1ninu"), { server: 49, name: "1ninu" });
  assert.deepEqual(parseMember("S60CameliaJoy"), { server: 60, name: "CameliaJoy" });
  assert.deepEqual(parseMember("S1. Rhee"), { server: 1, name: "Rhee" });
  assert.deepEqual(parseMember("S.29 RockDoc"), { server: 29, name: "RockDoc" });
  assert.equal(parseMember("TOTAL"), null);
});

test("sheet dates: the weekday fixes a mistyped day; the year comes from the tab or the weekday", () => {
  assert.equal(parseDay("Wed. Sept 31", 2026), "2026-09-30");   // no Sept 31: Wednesday is the 30th
  assert.equal(parseDay("Wed. Sept 24", 2026), "2026-09-23");   // typed 24, the Wednesday is the 23rd
  assert.equal(parseDay("Tues. June 09", 2026), "2026-06-09");
  assert.equal(parseDay("Sat.Aug 29", 2026), "2026-08-29");
  assert.equal(parseDay("Sun. Oct 18", undefined, new Date("2026-12-10T12:00:00Z")), "2026-10-18");
  assert.equal(parseDay("August 02, 2026"), "2026-08-02");
});

test("reads the guild workbook: flower table, roster, history, G-Comp weeks, former members", () => {
  const wb = new ExcelJS.Workbook();
  const fl = wb.addWorksheet("FLOWER LIST");
  fl.addRow(["COLOUR", "VALUE", "FLOWER", "OWNERS"]);
  fl.addRow(["", 23, "Abutilon, Amethyst", "S11.Fuk Mi, S11.HECATE, S.29 RockDoc"]);
  fl.addRow(["", null, "Moon, Bright (S1 only)", "S1.Bee"]);
  fl.addRow(["GREEN", null, "Blue-leaf Sago Palm", ""]);
  const c = wb.addWorksheet("CONTRIBUTION");
  c.addRow(["", "", "", "", "Sun. Oct 18", "", "Sun. Oct 11", ""]);
  c.addRow(["ROLE", "TOTAL", "MEMBER", "LEV", "Const", "Comp", "CONST", "COMP"]);
  c.addRow(["PREZ", "17.4k", "S41.Mars", "54", "", "800", "120", "24|1310"]);
  c.addRow(["MEMB", "30", "S64.AbajoJuno", "25", "ZERO", ""]);
  const h = wb.addWorksheet("HIST SEPT 2026");
  h.addRow(["", "", "", "Wed. Sept 31", "", "Tue. Sept 30", ""]);
  h.addRow(["", "MEMBER", "LEV", "CONST", "COMP", "CONST", "COMP"]);
  h.addRow(["16k", "S41.Mars", "53", "120", "5|214", "120", "3|126"]);
  const cs = wb.addWorksheet("COMP STATS");
  cs.addRow([null, "October 18, 2026"]);
  cs.addRow([null, "RANK", "GUILD", "ID #", "LEVEL", "MEMBERS", "TOT PTS", "AVG PER"]);
  cs.addRow([null, "1", "QUEENS", "1100013", "11", "48/48", "27727", "578"]);
  cs.addRow([null, "2", "ValinorAF", "2800064", "6", "22/31", "25477", "1158"]);
  const g = wb.addWorksheet("GONE");
  g.addRow([null, "S56.Alvorecer7", null, "S43.JD"]);

  const flowers = parseFlowerTable(fl)!;
  assert.deepEqual(flowers[0], { name: "Abutilon, Amethyst", points: 23, trackable: true, owners: [[11, "Fuk Mi"], [11, "HECATE"], [29, "RockDoc"]] });
  assert.equal(flowers[1].name, "Moon, Bright");
  assert.equal(flowers[2].trackable, false);

  const d = parseGuildWorkbook(wb, new Date("2026-12-10T12:00:00Z"))!;
  assert.equal(d.rosterDay, "2026-10-18");
  assert.deepEqual(d.roster[0], { server: 41, name: "Mars", role: "PREZ", contribution: 17400, level: 54 });
  assert.equal(d.roster[1].contribution, 30);
  assert.deepEqual(d.snapshots.map((s) => s.day).sort(), ["2026-09-30", "2026-10-18", "2026-10-18"]);
  const mars = d.days.filter((x) => x.name === "Mars").sort((a, b) => a.day.localeCompare(b.day));
  assert.deepEqual(mars.map((x) => [x.day, x.construction, x.compQuests, x.compPoints]), [
    ["2026-09-29", 120, 3, 126], ["2026-09-30", 120, 5, 214], ["2026-10-11", 120, 24, 1310], ["2026-10-18", null, null, 800],
  ]);
  assert.deepEqual(d.weeks.map((w) => [w.week, w.rank, w.guild, w.points]), [["2026-10-18", 1, "QUEENS", 27727], ["2026-10-18", 2, "ValinorAF", 25477]]);
  assert.deepEqual(d.gone, [{ server: 56, name: "Alvorecer7" }, { server: 43, name: "JD" }]);
});
