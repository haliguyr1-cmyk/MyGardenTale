import "server-only";

/** The Christmas tab shows in the menu from December 1 to January 6. The page itself works all year. */
export function isChristmasSeason(now = new Date()) {
  const m = now.getUTCMonth(), d = now.getUTCDate();
  return m === 11 || (m === 0 && d <= 6);
}

/** The Christmas this season is counting towards (this year's, or last year's until January 6). */
export function christmasYear(now = new Date()) {
  return now.getUTCMonth() === 0 ? now.getUTCFullYear() - 1 : now.getUTCFullYear();
}

/** The Discord channel where the bot posts members' trees (set with /christmas_channel). */
export type ChristmasChannel = { id: string; name: string; at: string };
