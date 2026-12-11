/**
 * Reads flower facts out of My Garden Tale wiki pages (mygardentale.wiki.gg, a MediaWiki site).
 * Pure functions, no network: wiki.ts does the fetching. Written to tolerate the infobox's exact
 * template and parameter names changing: parameters are matched by meaning, not exact spelling.
 */

export const WIKI_BASE = "https://mygardentale.wiki.gg";
export const WIKI_API = `${WIKI_BASE}/api.php`;
export const wikiPageUrl = (title: string) => `${WIKI_BASE}/wiki/${encodeURIComponent(title.replace(/ /g, "_")).replace(/%2F/g, "/")}`;

export type WikiFlower = {
  title: string;
  description: string | null;
  price: number | null;
  exp: number | null;
  rarity: string | null;
  flowerType: string | null;
  seasons: string[];
  light: string | null;
  color: string | null;
  source: string | null;
  vase: string | null;
  materials: string | null;
  image: string | null; // file name from the infobox, e.g. "AmethystAbutilon.png"
  fields: Record<string, string>; // every parameter, cleaned
};

/** Finds the matching "}}" for the "{{" at `start`, counting nested templates. */
function templateEnd(text: string, start: number): number {
  let depth = 0;
  for (let i = start; i < text.length - 1; i++) {
    if (text[i] === "{" && text[i + 1] === "{") { depth++; i++; continue; }
    if (text[i] === "}" && text[i + 1] === "}") { depth--; i++; if (depth === 0) return i + 1; }
  }
  return -1;
}

/** Splits a template body on "|" that aren't inside [[links]] or nested {{templates}}. */
function splitParams(body: string): string[] {
  const out: string[] = [];
  let depthT = 0, depthL = 0, cur = "";
  for (let i = 0; i < body.length; i++) {
    const two = body.slice(i, i + 2);
    if (two === "{{") { depthT++; cur += two; i++; continue; }
    if (two === "}}") { depthT--; cur += two; i++; continue; }
    if (two === "[[") { depthL++; cur += two; i++; continue; }
    if (two === "]]") { depthL--; cur += two; i++; continue; }
    if (body[i] === "|" && depthT === 0 && depthL === 0) { out.push(cur); cur = ""; continue; }
    cur += body[i];
  }
  out.push(cur);
  return out;
}

/** Wiki markup to plain text: links, bold/italic, <br>, HTML tags, small templates, refs. */
export function cleanValue(raw: string): string {
  let s = raw;
  s = s.replace(/<ref[^>]*\/>/gi, "").replace(/<ref[^>]*>[\s\S]*?<\/ref>/gi, "");
  s = s.replace(/<!--[\s\S]*?-->/g, "");
  s = s.replace(/<br\s*\/?>/gi, ", ");
  s = s.replace(/\[\[(?:File|Image):[^\]]*\]\]/gi, "");
  s = s.replace(/\[\[[^\]|]*\|([^\]]*)\]\]/g, "$1").replace(/\[\[([^\]]*)\]\]/g, "$1");
  s = s.replace(/\[https?:\/\/\S+\s+([^\]]*)\]/g, "$1");
  // {{Icon|Purple}} / {{Rarity|Purple}} -> last positional argument; {{x}} -> x
  for (let guard = 0; guard < 5 && /\{\{[^{}]*\}\}/.test(s); guard++) {
    s = s.replace(/\{\{([^{}]*)\}\}/g, (_, inner: string) => {
      const parts = inner.split("|").map((p) => p.trim()).filter((p) => p && !p.includes("="));
      return parts.length > 1 ? parts[parts.length - 1] : parts[0] ?? "";
    });
  }
  s = s.replace(/'''?/g, "").replace(/<[^>]+>/g, "");
  s = s.replace(/&nbsp;/g, " ").replace(/&amp;/g, "&").replace(/&#39;|&apos;/g, "'").replace(/&quot;/g, '"');
  s = s.replace(/\s*\n\s*[*#]?\s*/g, ", ").replace(/^[*#]\s*/, "");
  s = s.replace(/\s+/g, " ").replace(/(,\s*)+/g, ", ").replace(/^[,\s]+|[,\s]+$/g, "");
  return s.trim();
}

const norm = (k: string) => k.toLowerCase().replace(/[^a-z0-9]/g, "");

/** Which meaning each infobox parameter has, by its normalised name. First match wins. */
const KEYS: [keyof Omit<WikiFlower, "title" | "fields" | "seasons">, string[]][] = [
  ["image", ["image", "image1", "img", "picture", "icon"]],
  ["description", ["description", "desc", "quote", "flavor", "flavortext", "text"]],
  ["price", ["price", "sellprice", "sell", "value", "cost"]],
  ["exp", ["exp", "xp", "experience"]],
  ["rarity", ["rarity", "flowerrarity"]],
  ["flowerType", ["flowertype", "type"]],
  ["light", ["lightrequirement", "light", "sunlight"]],
  ["color", ["flowercolor", "flowercolour", "color", "colour"]],
  ["source", ["howtoobtain", "source", "obtain", "obtained", "obtainedfrom", "howtoget"]],
  ["vase", ["availablevase", "vase", "vases", "availablevases"]],
  ["materials", ["cultivationmaterials", "materials", "cultivation"]],
];
const SEASON_KEYS = ["flowerseason", "season", "seasons", "flowerseasons"];
/** A template counts as the flower infobox if it has at least two of these. */
const MARKERS = new Set(["rarity", "flowerrarity", "price", "exp", "flowertype", "flowerseason", "season", "lightrequirement", "flowercolor", "availablevase"]);

const toNum = (s: string | undefined) => {
  if (!s) return null;
  // "1,200 coins" (cleanValue may have turned it into "1, 200") -> 1200
  const m = s.match(/\d{1,3}(?:,\s?\d{3})+|\d+/);
  return m ? Number(m[0].replace(/\D/g, "")) : null;
};

/** Returns the flower infobox read from a page's wikitext, or null if the page has none (not a flower page). */
export function parseFlowerPage(title: string, wikitext: string): WikiFlower | null {
  for (let i = wikitext.indexOf("{{"); i !== -1; i = wikitext.indexOf("{{", i + 2)) {
    const end = templateEnd(wikitext, i);
    if (end === -1) break;
    const params = splitParams(wikitext.slice(i + 2, end - 2)).slice(1);
    const fields: Record<string, string> = {};
    const raw: Record<string, string> = {};
    for (const p of params) {
      const eq = p.indexOf("=");
      if (eq === -1) continue;
      const key = p.slice(0, eq).trim();
      if (!key) continue;
      raw[norm(key)] = p.slice(eq + 1);
      const v = cleanValue(p.slice(eq + 1));
      if (v) fields[key] = v;
    }
    const found = Object.keys(raw).filter((k) => MARKERS.has(k) && cleanValue(raw[k]));
    if (found.length < 2) continue;

    const pick = (names: string[]) => {
      for (const n of names) {
        const v = raw[n] != null ? cleanValue(raw[n]) : "";
        if (v) return v;
      }
      return null;
    };
    const out: WikiFlower = {
      title, fields, seasons: [], description: null, price: null, exp: null, rarity: null, flowerType: null,
      light: null, color: null, source: null, vase: null, materials: null, image: null,
    };
    for (const [field, names] of KEYS) {
      const v = pick(names);
      if (field === "price" || field === "exp") out[field] = toNum(v ?? undefined);
      else if (field === "image") {
        const rawImg = names.map((n) => raw[n]).find((x) => x && x.trim()) ?? "";
        const file = rawImg.match(/(?:File|Image):([^|\]]+)/i)?.[1] ?? rawImg.split("|")[0];
        out.image = file.replace(/[[\]]/g, "").trim() || null;
      } else (out as Record<string, unknown>)[field] = v;
    }
    const seasons = pick(SEASON_KEYS);
    out.seasons = seasons ? seasons.split(/\s*(?:,|\/|;| and )\s*/i).map((s) => s.trim()).filter(Boolean) : [];
    return out;
  }
  return null;
}

/** Main-namespace links on the Flowers list page, in order, without duplicates. */
export function flowerListTitles(links: { ns: number; title: string; exists?: boolean }[]): string[] {
  const seen = new Set<string>();
  const out: string[] = [];
  for (const l of links) {
    if (l.ns !== 0 || l.exists === false || seen.has(l.title)) continue;
    seen.add(l.title);
    out.push(l.title);
  }
  return out;
}
