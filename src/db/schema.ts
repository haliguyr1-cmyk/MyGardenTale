import { sql } from "drizzle-orm";
import {
  boolean, date, index, integer, jsonb, pgTable, primaryKey, serial, text, timestamp, uniqueIndex,
} from "drizzle-orm/pg-core";

/**
 * Every flower in the game. Name, picture and game facts come from the My Garden Tale wiki
 * (mygardentale.wiki.gg); points and "trackable" are the guild's own data (from the old sheet).
 */
export const flowers = pgTable("flowers", {
  id: serial("id").primaryKey(),
  slug: text("slug").notNull().unique(),
  name: text("name").notNull(),
  /** Wiki page title, e.g. "Amethyst Abutilon". Null for flowers the wiki doesn't have (yet). */
  wikiTitle: text("wiki_title").unique(),
  imageUrl: text("image_url"),
  description: text("description"),
  price: integer("price"),
  exp: integer("exp"),
  rarity: text("rarity"),
  flowerType: text("flower_type"),
  seasons: text("seasons").array().notNull().default(sql`'{}'::text[]`),
  light: text("light"),
  color: text("color"),
  source: text("source"),
  vase: text("vase"),
  materials: text("materials"),
  /** Every infobox field as read from the wiki, so new wiki fields show up without code changes. */
  wiki: jsonb("wiki").$type<Record<string, string>>(),
  /** Guild competition points (14, 21, 23, 25, 28, 30). Null = not known yet. */
  points: integer("points"),
  /** False for "greens": recognised species that aren't point-tracked. */
  trackable: boolean("trackable").notNull().default(true),
  wikiSyncedAt: timestamp("wiki_synced_at", { withTimezone: true }),
  createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
  updatedAt: timestamp("updated_at", { withTimezone: true }).notNull().defaultNow(),
}, (t) => [index("flowers_points_idx").on(t.points)]);

/**
 * Other names that mean the same flower: old wiki names (renames), sheet spellings ("Moon, Peach").
 * key = canonicalKey(name): lowercase words, sorted, so word order and punctuation don't matter.
 */
export const flowerAliases = pgTable("flower_aliases", {
  key: text("key").primaryKey(),
  name: text("name").notNull(),
  flowerId: integer("flower_id").notNull().references(() => flowers.id, { onDelete: "cascade" }),
  source: text("source").notNull().default("sheet"), // wiki-redirect | sheet | admin
});

/** A player in the game: server number + in-game name. May be linked to a Discord account. */
export const players = pgTable("players", {
  id: serial("id").primaryKey(),
  name: text("name").notNull(),
  server: integer("server").notNull(),
  discordId: text("discord_id").unique(),
  discordName: text("discord_name"),
  avatarUrl: text("avatar_url"),
  /** In this Discord server (a guild member), as opposed to an owner from another guild. */
  isMember: boolean("is_member").notNull().default(false),
  /** From the guild sheet's CONTRIBUTION tab: "member" (on the roster) or "gone" (left the guild). */
  guildStatus: text("guild_status"),
  role: text("role"), // PREZ | VP | STEW | ELITE | MEMB
  level: integer("level"),
  contribution: integer("contribution"), // total guild contribution
  statsDay: date("stats_day"), // the sheet day these numbers are from
  createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
  updatedAt: timestamp("updated_at", { withTimezone: true }).notNull().defaultNow(),
}, (t) => [uniqueIndex("players_server_name_idx").on(t.server, sql`lower(${t.name})`)]);

/** Who owns which flower. */
export const flowerOwners = pgTable("flower_owners", {
  flowerId: integer("flower_id").notNull().references(() => flowers.id, { onDelete: "cascade" }),
  playerId: integer("player_id").notNull().references(() => players.id, { onDelete: "cascade" }),
  source: text("source").notNull().default("sheet"), // sheet | scan | site | discord
  addedAt: timestamp("added_at", { withTimezone: true }).notNull().defaultNow(),
}, (t) => [primaryKey({ columns: [t.flowerId, t.playerId] }), index("flower_owners_player_idx").on(t.playerId)]);

/** Public flower requests (/flower_request, Requests page). */
export const requests = pgTable("requests", {
  id: serial("id").primaryKey(),
  flowerId: integer("flower_id").notNull().references(() => flowers.id, { onDelete: "cascade" }),
  requesterDiscordId: text("requester_discord_id"),
  requesterName: text("requester_name").notNull(),
  quantity: integer("quantity").notNull(),
  delivery: text("delivery").notNull(), // fields | stalls | either
  note: text("note"),
  status: text("status").notNull().default("open"), // open | filled | cancelled
  filledBy: text("filled_by"),
  closedAt: timestamp("closed_at", { withTimezone: true }),
  createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
}, (t) => [index("requests_status_idx").on(t.status)]);

/** One member's numbers for one day, from the CONTRIBUTION and HIST tabs. */
export const memberDays = pgTable("member_days", {
  playerId: integer("player_id").notNull().references(() => players.id, { onDelete: "cascade" }),
  day: date("day").notNull(),
  construction: integer("construction"), // daily construction contribution (0-120)
  compQuests: integer("comp_quests"), // G-Comp quests done so far that week
  compPoints: integer("comp_points"), // G-Comp points so far that week
}, (t) => [primaryKey({ columns: [t.playerId, t.day] }), index("member_days_day_idx").on(t.day)]);

/** A member's totals as of a day (each tab's newest date): contribution, level, role. */
export const memberSnapshots = pgTable("member_snapshots", {
  playerId: integer("player_id").notNull().references(() => players.id, { onDelete: "cascade" }),
  day: date("day").notNull(),
  contribution: integer("contribution"),
  level: integer("level"),
  role: text("role"),
}, (t) => [primaryKey({ columns: [t.playerId, t.day] })]);

/** Weekly G-Comp results from the COMP STATS tab: the top guilds of each week. */
export const compWeeks = pgTable("comp_weeks", {
  week: date("week").notNull(),
  rank: integer("rank"),
  guild: text("guild").notNull(),
  guildCode: text("guild_code"),
  level: integer("level"),
  members: text("members"), // "33/40"
  points: integer("points"),
  avgPoints: integer("avg_points"),
}, (t) => [primaryKey({ columns: [t.week, t.guild] })]);

/** Gift / promo codes (replaces the Firebase "MGT Queens" codes and the bot's in-memory list). */
export const codes = pgTable("codes", {
  id: serial("id").primaryKey(),
  code: text("code").notNull().unique(),
  kind: text("kind").notNull().default("gift"), // gift | cdkey
  window: text("window"), // cdkey time window, e.g. "22:00–22:30 EST"
  rewards: text("rewards"),
  expiresAt: timestamp("expires_at", { withTimezone: true }),
  postedBy: text("posted_by"),
  createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
});

/**
 * The G-Comp quest board read from Quest-tab screenshots (/gcomp_scan). One row per slot (1-66).
 * label: "Harvest Peach Moon", or a quest typed by a member ("Purchase VIP shop items").
 */
export const gcompSlots = pgTable("gcomp_slots", {
  slot: integer("slot").primaryKey(),
  label: text("label"),
  flowerId: integer("flower_id").references(() => flowers.id, { onDelete: "set null" }),
  state: text("state").notNull().default("available"), // available | ongoing | cooldown
  points: integer("points"), // as shown in game (gold cards show double)
  gold: boolean("gold").notNull().default(false),
  /** The card's picture from the screenshot (small JPEG data URL), shown until the quest is named. */
  image: text("image"),
  readyAt: timestamp("ready_at", { withTimezone: true }), // when a cooldown ends
  updatedBy: text("updated_by"),
  updatedAt: timestamp("updated_at", { withTimezone: true }).notNull().defaultNow(),
});

/**
 * Gallery screenshots uploaded on the Me page, waiting for the bot on the PC to read them (free local OCR).
 * The picture is dropped once it has been read; `result` keeps what was found for the member to review.
 */
export const uploads = pgTable("uploads", {
  id: serial("id").primaryKey(),
  playerId: integer("player_id").notNull().references(() => players.id, { onDelete: "cascade" }),
  status: text("status").notNull().default("pending"), // pending | reading | done | failed | applied | discarded
  image: text("image"), // base64 JPEG, cleared after reading
  result: jsonb("result").$type<{ cards: ScanCard[] }>(),
  error: text("error"),
  createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
  updatedAt: timestamp("updated_at", { withTimezone: true }).notNull().defaultNow(),
}, (t) => [index("uploads_status_idx").on(t.status), index("uploads_player_idx").on(t.playerId)]);

/**
 * G-Comp Quest-tab screenshots posted on the website by admins and moderators. One batch is one board scan
 * (up to 10 screenshots, read together like /gcomp_scan); the bot on the PC reads it and saves the board.
 */
export const gcompBatches = pgTable("gcomp_batches", {
  id: serial("id").primaryKey(),
  by: text("by"),
  status: text("status").notNull().default("open"), // open (uploading) | pending | reading | done | failed
  result: jsonb("result").$type<GcompScanResult>(),
  error: text("error"),
  createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
  updatedAt: timestamp("updated_at", { withTimezone: true }).notNull().defaultNow(),
}, (t) => [index("gcomp_batches_status_idx").on(t.status)]);

export const gcompShots = pgTable("gcomp_shots", {
  id: serial("id").primaryKey(),
  batchId: integer("batch_id").notNull().references(() => gcompBatches.id, { onDelete: "cascade" }),
  image: text("image").notNull(), // base64 JPEG, deleted once the batch is read
  createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
}, (t) => [index("gcomp_shots_batch_idx").on(t.batchId)]);

/** What the bot found in a batch. */
export type GcompScanResult = { slots: number; open: number; ongoing: number; cooldown: number; recognised: number; unknown: number; unreadable: number };

/** Cards named on the website's G-Comp page, for the bot to learn (it also names other copies of the picture). */
export const gcompLabels = pgTable("gcomp_labels", {
  id: serial("id").primaryKey(),
  slot: integer("slot").notNull(),
  name: text("name").notNull(),
  flowerId: integer("flower_id").references(() => flowers.id, { onDelete: "set null" }),
  image: text("image"),
  by: text("by"),
  learned: boolean("learned").notNull().default(false),
  createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
});

/** One card read from a gallery screenshot. */
export type ScanCard = {
  state: "owned" | "not_cultivated";
  raw: string | null; // what the OCR read
  flowerId: number | null; // the flower it matched, if any
  name: string | null;
  score: number; // 1 = exact, lower = a guess worth checking
};

/** Names a member scanned that matched no flower, for an admin to sort out. */
export const missingReports = pgTable("missing_reports", {
  id: serial("id").primaryKey(),
  rawName: text("raw_name").notNull(),
  reportedBy: text("reported_by"),
  reportedByName: text("reported_by_name"),
  createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
});

/** An uploaded Excel file waiting for an admin to choose Merge or Replace. */
export const imports = pgTable("imports", {
  id: serial("id").primaryKey(),
  filename: text("filename").notNull(),
  createdBy: text("created_by"),
  parsed: jsonb("parsed").$type<ParsedFlower[]>().notNull(),
  guild: jsonb("guild").$type<GuildData | null>(),
  summary: jsonb("summary").$type<Record<string, unknown>>(),
  status: text("status").notNull().default("preview"), // preview | applied | discarded
  mode: text("mode"),
  createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
});

/**
 * A member's decorated Christmas tree, sent from the Christmas page for the bot to post in the tree channel.
 * One per member per year: sending again replaces the picture and the bot edits its earlier post.
 */
export const christmasTrees = pgTable("christmas_trees", {
  id: serial("id").primaryKey(),
  year: integer("year").notNull(),
  discordId: text("discord_id").notNull(),
  name: text("name").notNull(),
  decorators: text("decorators").array().notNull().default(sql`'{}'::text[]`),
  note: text("note"),
  image: text("image"), // base64 JPEG, cleared once posted
  status: text("status").notNull().default("pending"), // pending | posting | posted | failed
  messageId: text("message_id"), // the bot's Discord message, edited when the tree is sent again
  channelId: text("channel_id"),
  error: text("error"),
  createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
  updatedAt: timestamp("updated_at", { withTimezone: true }).notNull().defaultNow(),
}, (t) => [uniqueIndex("christmas_trees_year_member_idx").on(t.year, t.discordId), index("christmas_trees_status_idx").on(t.status)]);

/** Key/value settings: admin role ids the bot reports, G-Comp webhook, last sync results. */
export const settings = pgTable("settings", {
  key: text("key").primaryKey(),
  value: jsonb("value"),
  updatedAt: timestamp("updated_at", { withTimezone: true }).notNull().defaultNow(),
});

export type SheetPlayer = { server: number; name: string };
export type GuildData = {
  roster: (SheetPlayer & { role: string | null; contribution: number | null; level: number | null })[];
  rosterDay: string | null; // the CONTRIBUTION tab's newest day (YYYY-MM-DD)
  snapshots: (SheetPlayer & { day: string; role: string | null; contribution: number | null; level: number | null })[];
  days: (SheetPlayer & { day: string; construction: number | null; compQuests: number | null; compPoints: number | null })[];
  weeks: { week: string; rank: number | null; guild: string; guildCode: string | null; level: number | null; members: string | null; points: number | null; avgPoints: number | null }[];
  gone: SheetPlayer[];
};

export type ParsedFlower = {
  name: string;
  points: number | null;
  trackable: boolean;
  owners: [number, string][];
};
