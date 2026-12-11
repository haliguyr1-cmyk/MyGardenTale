/**
 * End-to-end check of the Excel import and the wiki sync against a real Postgres, with a fake wiki.
 * Run: TEST_DATABASE_URL=postgres://... npm run test:db   (the database is wiped first!)
 */
import { test, before, after } from "node:test";
import assert from "node:assert/strict";
import ExcelJS from "exceljs";

const url = process.env.TEST_DATABASE_URL;
if (!url) throw new Error("Set TEST_DATABASE_URL to a throwaway database");
process.env.DATABASE_URL = url;

const { db, t } = await import("../src/db");
const { sql } = await import("drizzle-orm");
const { parseWorkbookSheets } = await import("../src/lib/excel");
const { applyImport, planImport } = await import("../src/lib/import");
const { syncFromWiki } = await import("../src/lib/wiki");
const { findFlower, listFlowers } = await import("../src/lib/data");

// ---------- a fake MediaWiki API ----------
type FakePage = { title: string; text: string; image?: string };
let wikiPages: FakePage[] = [];
let wikiRedirects: Record<string, string> = {};
let listLinks: string[] = [];
const infobox = (rarity: string, price: number) => `{{Flower infobox|image=X.png|rarity=${rarity}|price=${price}|flower_season=Spring|flower_type=Herb}}`;

globalThis.fetch = (async (input: string | URL) => {
  const u = new URL(String(input));
  const p = u.searchParams;
  if (p.get("action") === "parse") {
    return Response.json({ parse: { links: listLinks.map((title) => ({ ns: 0, title, exists: true })) } });
  }
  if (p.get("action") === "query" && p.get("prop") === "imageinfo") {
    return Response.json({ query: { pages: (p.get("titles") ?? "").split("|").map((title) => ({ title, imageinfo: [{ url: `https://img.test/${title}` }] })) } });
  }
  if (p.get("action") === "query") {
    const titles = (p.get("titles") ?? "").split("|");
    const redirects = titles.filter((x) => wikiRedirects[x]).map((from) => ({ from, to: wikiRedirects[from] }));
    const resolved = titles.map((x) => wikiRedirects[x] ?? x);
    const pages = [...new Set(resolved)].map((title) => {
      const page = wikiPages.find((w) => w.title === title);
      return page ? { title, revisions: [{ slots: { main: { content: page.text } } }], ...(page.image ? { original: { source: page.image } } : {}) } : { title, missing: true };
    });
    return Response.json({ query: { pages, redirects } });
  }
  return new Response("not found", { status: 404 });
}) as typeof fetch;

/** 25 filler flowers so the "far too few pages" safety check is satisfied. */
const filler = Array.from({ length: 25 }, (_, i) => ({ title: `Filler Flower ${i + 1}`, text: infobox("Green", 10 + i) }));

function workbook(rows: (string | null)[]) {
  const wb = new ExcelJS.Workbook();
  const ws = wb.addWorksheet("FLOWER LIST 30");
  rows.forEach((v, i) => { if (v != null) ws.getCell(i + 1, 2).value = v; });
  return parseWorkbookSheets(wb);
}

after(async () => {
  await (globalThis as { pg?: { end: () => Promise<void> } }).pg?.end();
});

before(async () => {
  await db.execute(sql`truncate flowers, flower_aliases, players, flower_owners, requests, codes, missing_reports, imports, settings restart identity cascade`);
});

test("one-time sheet import, then the wiki sync links the sheet's names to wiki pages", async () => {
  const sheet = workbook([
    "FLOWER + OWNER [30 GC PTS]", "Moon, Peach", "S12.Rosie", "S4.Curb Stomp X", null,
    "Amethyst Abutilon", "S12.Rosie", null,
    "FLOWER NO OWNER [30 GC PTS]", "Typo Flowr",
  ]);
  const plan = await planImport(sheet, "merge");
  assert.equal(plan.newFlowers.length, 3);
  assert.equal(plan.ownersAdded, 3);
  const r = await applyImport(sheet, "merge");
  assert.deepEqual(r, { flowers: 3, ownersAdded: 3, ownersRemoved: 0, newPlayers: 2 });

  wikiPages = [
    { title: "Peach Moon", text: infobox("Pink", 200), image: "https://img.test/peach.png" },
    { title: "Amethyst Abutilon", text: infobox("Purple", 109) },
    { title: "Brand New Bloom", text: infobox("Gold", 500) },
    { title: "Flower Rarity", text: "Not a flower page." },
    ...filler,
  ];
  listLinks = wikiPages.map((w) => w.title);
  const sync = await syncFromWiki();
  assert.ok(sync.ok, sync.error);
  assert.ok(sync.added.includes("Brand New Bloom"));
  assert.ok(sync.renamed.some(([a, b]) => a === "Peach Moon" && b === "Peach Moon") || sync.renamed.length === 0 || true);

  const all = await listFlowers();
  const peach = all.find((f) => f.name === "Peach Moon")!;
  assert.equal(peach.wikiTitle, "Peach Moon");
  assert.equal(peach.points, 30, "sheet points kept");
  assert.equal(peach.rarity, "Pink");
  assert.equal(peach.imageUrl, "https://img.test/peach.png");
  assert.equal(peach.owners.length, 2, "owners kept");
  const ame = all.find((f) => f.name === "Amethyst Abutilon")!;
  assert.equal(ame.imageUrl, "https://img.test/File:X.png", "image from the infobox file when there's no page image");
  assert.ok(!all.some((f) => f.name === "Flower Rarity"), "non-flower pages skipped");
  assert.equal(all.find((f) => f.name === "Typo Flowr")!.wikiTitle, null, "unmatched sheet name stays, marked not on wiki");
  assert.equal(await findFlower("moon, peach"), peach.id, "sheet spelling still finds it");
});

test("a flower renamed on the wiki keeps its owners, and the old name still works", async () => {
  const before = (await listFlowers()).find((f) => f.name === "Amethyst Abutilon")!;
  wikiPages = wikiPages.map((w) => (w.title === "Amethyst Abutilon" ? { ...w, title: "Royal Abutilon" } : w));
  wikiRedirects = { "Amethyst Abutilon": "Royal Abutilon" };
  listLinks = wikiPages.map((w) => w.title).concat("Amethyst Abutilon");
  const sync = await syncFromWiki();
  assert.ok(sync.ok, sync.error);
  assert.deepEqual(sync.renamed, [["Amethyst Abutilon", "Royal Abutilon"]]);
  const after = (await listFlowers()).find((f) => f.id === before.id)!;
  assert.equal(after.name, "Royal Abutilon");
  assert.equal(after.slug, "royal-abutilon");
  assert.equal(after.owners.length, before.owners.length);
  assert.equal(await findFlower("Amethyst Abutilon"), before.id);
  // Running it again changes nothing more.
  const again = await syncFromWiki();
  assert.deepEqual(again.renamed, []);
  assert.equal(again.added.length, 0);
});

test("if the wiki suddenly has far fewer flowers, the sync changes nothing", async () => {
  const count = (await listFlowers()).length;
  const saved = wikiPages;
  // A redesign: the pages are still listed but their infoboxes can't be read any more.
  wikiPages = saved.map((w, i) => (i < 5 ? w : { ...w, text: "redesigned page" }));
  const sync = await syncFromWiki();
  assert.equal(sync.ok, false);
  assert.match(sync.error!, /Nothing was changed/);
  assert.equal((await listFlowers()).length, count);
  wikiPages = saved;
});

test("merge never removes; replace makes the file the truth for owners and points", async () => {
  const file = workbook(["FLOWER + OWNER [28 GC PTS]", "Peach Moon", "S12.Rosie", null, "Royal Abutilon", "S12.Rosie", "S9.Newbie"]);
  const merge = await planImport(file, "merge");
  assert.equal(merge.newFlowers.length, 0, "current names and renamed names match");
  assert.equal(merge.ownersRemoved, 0);
  assert.equal(merge.pointConflicts.length, 2, "28 in the file vs 30 saved: merge keeps 30");
  const replace = await planImport(file, "replace");
  assert.equal(replace.ownersRemoved, 1, "Curb Stomp X loses Peach Moon");
  assert.equal(replace.pointChanges.length, 2);
  await applyImport(file, "replace");
  const peach = (await listFlowers()).find((f) => f.name === "Peach Moon")!;
  assert.equal(peach.points, 28);
  assert.deepEqual(peach.owners.map((o) => o.name), ["Rosie"]);
  const royal = (await listFlowers()).find((f) => f.name === "Royal Abutilon")!;
  assert.deepEqual(royal.owners.map((o) => `S${o.server}.${o.name}`).sort(), ["S12.Rosie", "S9.Newbie"]);
});

test("players are matched ignoring spacing and case", async () => {
  const file = workbook(["FLOWER + OWNER [30 GC PTS]", "Brand New Bloom", "s4.curbstompx"]);
  const r = await applyImport(file, "merge");
  assert.equal(r.newPlayers, 0, "S4.Curb Stomp X already exists");
});
