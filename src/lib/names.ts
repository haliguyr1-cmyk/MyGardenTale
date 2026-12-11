/**
 * Flower name rules shared by the website, the Excel import and (in Python) the bot.
 * Keep in step with bot/mgt/names.py.
 */

/** Lowercase word tokens; punctuation (commas, hyphens, apostrophes) only separates words. */
export function tokenize(name: string): string[] {
  const plain = name.normalize("NFKD").replace(/[̀-ͯ]/g, "").toLowerCase().replace(/['’]/g, "");
  return plain.match(/[a-z0-9]+/g) ?? [];
}

/** Same words in any order = same flower: "Peach Moon", "Moon, Peach" and "moon peach" all match. */
export function canonicalKey(name: string): string {
  return tokenize(name).sort().join(" ");
}

/** "Moon, Peach" reads as "Peach Moon", the way the game shows it. */
export function displayName(name: string): string {
  const parts = name.split(",");
  if (parts.length === 2 && parts[0].trim() && parts[1].trim()) return `${parts[1].trim()} ${parts[0].trim()}`;
  return name.trim().replace(/\s+/g, " ");
}

/** URL-safe id: "Blue Baby's Breath" -> "blue-babys-breath". */
export function slugify(name: string): string {
  return tokenize(name).join("-") || "flower";
}

/** Player names compare without spaces/punctuation/case, and without a leading "S12." server prefix. */
export function normalizePlayer(name: string): string {
  return name.normalize("NFKD").replace(/[̀-ͯ]/g, "").replace(/^s\d+[.\s]+/i, "").toLowerCase().replace(/[^a-z0-9]/g, "");
}

/** Guild-competition point tiers and how they're shown (same colours as the bot's embeds). */
export const TIERS: Record<string, { label: string; color: string; dot: string }> = {
  "30": { label: "Dark Pink", color: "#C2185B", dot: "🩷" },
  "28": { label: "Light Pink", color: "#FF99CC", dot: "🌸" },
  "25": { label: "Gold", color: "#D4AF37", dot: "🟡" },
  "23": { label: "Dark Purple", color: "#6A3FA0", dot: "🟣" },
  "21": { label: "Light Purple", color: "#B19CD9", dot: "🟪" },
  "14": { label: "Blue", color: "#1E90FF", dot: "🔵" },
};
export const tierOf = (points: number | null | undefined) =>
  (points != null && TIERS[String(points)]) || { label: "Unknown", color: "#8a8a8a", dot: "⚪" };
export const POINT_TIERS = [30, 28, 25, 23, 21, 14] as const;
