import "server-only";
import { getSetting, setSetting } from "./settings";

/** The Christmas tab shows in the menu from December 1 to January 6. The page itself works all year. */
export function isChristmasSeason(now = new Date()) {
  const m = now.getUTCMonth(), d = now.getUTCDate();
  return m === 11 || (m === 0 && d <= 6);
}

/** The Christmas this season is counting towards (this year's, or last year's until January 6). */
export function christmasYear(now = new Date()) {
  return now.getUTCMonth() === 0 ? now.getUTCFullYear() - 1 : now.getUTCFullYear();
}

/** A member's note on the Christmas card wall. One per Discord account; posting again replaces it. */
export type Wish = { discordId: string; name: string; avatarUrl: string | null; text: string; at: string };

const key = (year: number) => `christmasWall:${year}`;
export const WISH_MAX = 280;

export async function getWall(year: number) {
  return (await getSetting<Wish[]>(key(year))) ?? [];
}

export async function saveWish(year: number, wish: Wish) {
  const list = (await getWall(year)).filter((w) => w.discordId !== wish.discordId);
  await setSetting(key(year), [wish, ...list].slice(0, 300));
}

export async function deleteWish(year: number, discordId: string) {
  await setSetting(key(year), (await getWall(year)).filter((w) => w.discordId !== discordId));
}
