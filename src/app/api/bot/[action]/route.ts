import { timingSafeEqual } from "node:crypto";
import type { NextRequest } from "next/server";
import { revalidatePath } from "next/cache";
import { and, asc, eq, inArray, lt, or, sql } from "drizzle-orm";
import { db, t } from "@/db";
import type { ScanCard } from "@/db/schema";
import {
  activeCodes, findFlower, flowerById, getOrCreatePlayer, getPlayer, nameCatalog, openRequests, setOwner,
} from "@/lib/data";
import { exportWorkbook } from "@/lib/export";
import { parseWorkbook } from "@/lib/excel";
import { applyImport, planImport } from "@/lib/import";
import { applyGuild, planGuild } from "@/lib/guild-import";
import { getSetting, setSetting } from "@/lib/settings";
import { christmasYear, type ChristmasChannel } from "@/lib/christmas";
import { getExtraAdmins } from "@/lib/session";
import { addExtraAdmin, removeExtraAdmin } from "@/lib/admins";
import { syncFromWiki } from "@/lib/wiki";

export const maxDuration = 60;

/**
 * API for the Python Discord bot: `Authorization: Bearer BOT_API_KEY`.
 * The bot checks Discord roles (President / Vice President) itself and says so with `admin: true`;
 * only it can see roles at command time.
 */
function authorized(req: NextRequest) {
  const key = process.env.BOT_API_KEY;
  const got = req.headers.get("authorization")?.replace(/^Bearer\s+/i, "") ?? "";
  if (!key || key.length < 16) return false;
  const a = Buffer.from(got), b = Buffer.from(key);
  return a.length === b.length && timingSafeEqual(a, b);
}

const siteUrl = () => (process.env.SITE_URL ?? "").replace(/\/$/, "");
const err = (error: string, status = 400) => Response.json({ error }, { status });

async function flowerOut(id: number) {
  const f = await flowerById(id);
  if (!f) return null;
  return {
    id: f.id, name: f.name, slug: f.slug, url: `${siteUrl()}/flowers/${f.slug}`, imageUrl: f.imageUrl,
    points: f.points, trackable: f.trackable, rarity: f.rarity, seasons: f.seasons, price: f.price,
    owners: f.owners.map((o) => ({ server: o.server, name: o.name, member: o.isMember, discordName: o.discordName })),
  };
}

async function playerByDiscord(discordId: string) {
  const [p] = await db.select().from(t.players).where(eq(t.players.discordId, discordId));
  return p ?? null;
}

export async function GET(req: NextRequest, ctx: RouteContext<"/api/bot/[action]">) {
  if (!authorized(req)) return err("unauthorized", 401);
  const { action } = await ctx.params;
  const q = req.nextUrl.searchParams;

  switch (action) {
    case "catalog":
      return Response.json(await nameCatalog());

    case "flower": {
      const id = q.get("id") ? Number(q.get("id")) : await findFlower(q.get("name") ?? "");
      return Response.json({ flower: id ? await flowerOut(id) : null });
    }

    case "me": {
      const p = await playerByDiscord(q.get("discordId") ?? "");
      if (!p) return Response.json({ player: null });
      const full = (await getPlayer(p.id))!;
      return Response.json({
        player: { id: p.id, name: p.name, server: p.server, url: `${siteUrl()}/players/${p.id}` },
        flowers: full.flowers.map((f) => ({ id: f.id, name: f.name, points: f.points })),
      });
    }

    case "players": {
      // Every owner name, for matching a Discord name against the sheet's owners (/link suggestions).
      const rows = await db.select({ id: t.players.id, name: t.players.name, server: t.players.server, linked: t.players.discordId }).from(t.players);
      return Response.json({ players: rows.map((r) => ({ ...r, linked: !!r.linked })) });
    }

    case "requests":
      return Response.json({ requests: (await openRequests()).map((r) => ({ ...r, url: `${siteUrl()}/flowers/${r.slug}` })) });

    case "codes":
      return Response.json({ codes: await activeCodes() });

    case "next-upload": {
      // The oldest waiting gallery screenshot (or one stuck "reading" for 10+ minutes), claimed for this bot.
      const stale = new Date(Date.now() - 10 * 60_000);
      const [u] = await db.select({ id: t.uploads.id }).from(t.uploads)
        .where(or(eq(t.uploads.status, "pending"), and(eq(t.uploads.status, "reading"), lt(t.uploads.updatedAt, stale))))
        .orderBy(asc(t.uploads.createdAt)).limit(1);
      if (!u) return Response.json({ upload: null });
      const [claimed] = await db.update(t.uploads).set({ status: "reading", updatedAt: new Date() })
        .where(eq(t.uploads.id, u.id)).returning({ id: t.uploads.id, image: t.uploads.image });
      return Response.json({ upload: claimed });
    }

    case "gcomp-board": {
      const rows = await db.select().from(t.gcompSlots);
      return Response.json({ slots: rows });
    }

    case "settings":
      return Response.json({ siteUrl: siteUrl() });

    case "next-gcomp": {
      // The oldest G-Comp batch posted on the website (or one stuck "reading" for 10+ minutes), with its screenshots.
      const stale = new Date(Date.now() - 10 * 60_000);
      const [b] = await db.select({ id: t.gcompBatches.id, by: t.gcompBatches.by }).from(t.gcompBatches)
        .where(or(eq(t.gcompBatches.status, "pending"), and(eq(t.gcompBatches.status, "reading"), lt(t.gcompBatches.updatedAt, stale))))
        .orderBy(asc(t.gcompBatches.createdAt)).limit(1);
      if (!b) return Response.json({ batch: null });
      await db.update(t.gcompBatches).set({ status: "reading", updatedAt: new Date() }).where(eq(t.gcompBatches.id, b.id));
      const shots = await db.select({ image: t.gcompShots.image }).from(t.gcompShots)
        .where(eq(t.gcompShots.batchId, b.id)).orderBy(asc(t.gcompShots.id));
      return Response.json({ batch: { ...b, images: shots.map((s) => s.image) } });
    }

    case "gcomp-labels": {
      // Cards named on the website that the bot hasn't learned yet.
      const rows = await db.select().from(t.gcompLabels).where(eq(t.gcompLabels.learned, false)).orderBy(asc(t.gcompLabels.id)).limit(20);
      return Response.json({ labels: rows });
    }

    case "extra-admins":
      return Response.json({ admins: await getExtraAdmins() });

    case "next-christmas-tree": {
      // The oldest tree waiting to be posted in the tree channel (or one stuck "posting" for 10+ minutes).
      const channel = await getSetting<ChristmasChannel>("christmasChannel");
      if (!channel?.id) return Response.json({ tree: null, channelId: null });
      const stale = new Date(Date.now() - 10 * 60_000);
      const [row] = await db.select({ id: t.christmasTrees.id }).from(t.christmasTrees)
        .where(or(eq(t.christmasTrees.status, "pending"), and(eq(t.christmasTrees.status, "posting"), lt(t.christmasTrees.updatedAt, stale))))
        .orderBy(asc(t.christmasTrees.updatedAt)).limit(1);
      if (!row) return Response.json({ tree: null, channelId: channel.id });
      const [tree] = await db.update(t.christmasTrees).set({ status: "posting", updatedAt: new Date() }).where(eq(t.christmasTrees.id, row.id)).returning();
      return Response.json({ tree, channelId: channel.id, pageUrl: `${siteUrl()}/christmas` });
    }

    case "export": {
      const buf = await exportWorkbook();
      return new Response(new Uint8Array(buf), { headers: { "Content-Type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" } });
    }
  }
  return err("unknown action", 404);
}

export async function POST(req: NextRequest, ctx: RouteContext<"/api/bot/[action]">) {
  if (!authorized(req)) return err("unauthorized", 401);
  const { action } = await ctx.params;
  const body = (await req.json().catch(() => ({}))) as Record<string, unknown>;
  const done = (data: Record<string, unknown> = {}) => {
    revalidatePath("/", "layout");
    return Response.json({ ok: true, ...data });
  };
  const ids = (v: unknown) => (Array.isArray(v) ? v.map(String).filter((x) => /^\d+$/.test(x)) : []);
  const isAdmin = body.admin === true;
  const discordId = String(body.discordId ?? "");

  switch (action) {
    case "admin-roles": {
      // Role ids of ADMIN_ROLE_NAMES (President, Vice President) and who holds them, kept current by the bot.
      await setSetting("adminInfo", {
        roleIds: ids(body.roleIds), userIds: ids(body.userIds),
        roleNames: Array.isArray(body.roleNames) ? body.roleNames.map(String) : [],
        missing: Array.isArray(body.missing) ? body.missing.map(String) : [], at: new Date().toISOString(),
        modRoleIds: ids(body.modRoleIds),
      });
      // Everyone in the Discord server counts as a guild member on the Players page.
      if (Array.isArray(body.memberIds)) {
        const members = new Set(ids(body.memberIds));
        const linked = await db.select({ id: t.players.id, discordId: t.players.discordId, isMember: t.players.isMember }).from(t.players);
        for (const p of linked) {
          const should = !!p.discordId && members.has(p.discordId);
          if (should !== p.isMember) await db.update(t.players).set({ isMember: should }).where(eq(t.players.id, p.id));
        }
      }
      return Response.json({ ok: true });
    }

    case "extra-admin": {
      // Grant or remove admin for one Discord account (only the bot's admins can ask for this).
      if (!isAdmin) return err("admins only", 403);
      const target = String(body.targetId ?? "");
      const admins = body.remove === true
        ? await removeExtraAdmin(target)
        : await addExtraAdmin(target, String(body.name ?? ""), String(body.by ?? ""));
      return Response.json({ ok: true, admins });
    }

    case "christmas-channel": {
      // /christmas_channel in Discord: where the bot posts members' trees.
      if (!isAdmin) return err("admins only", 403);
      const id = String(body.channelId ?? "");
      if (!/^\d+$/.test(id)) return err("That isn't a channel.");
      await setSetting("christmasChannel", { id, name: String(body.channelName ?? "").slice(0, 100), at: new Date().toISOString() } satisfies ChristmasChannel);
      // Posts in the old channel can't be edited from the new one: post every tree again there.
      await db.update(t.christmasTrees).set({ messageId: null }).where(and(eq(t.christmasTrees.year, christmasYear()), sql`${t.christmasTrees.channelId} is distinct from ${id}`));
      return Response.json({ ok: true });
    }

    case "christmas-tree-posted": {
      const id = Number(body.id);
      if (!Number.isFinite(id)) return err("missing id");
      if (body.error) {
        await db.update(t.christmasTrees).set({ status: "failed", error: String(body.error).slice(0, 300), updatedAt: new Date() }).where(eq(t.christmasTrees.id, id));
      } else {
        await db.update(t.christmasTrees).set({
          status: "posted", image: null, error: null, messageId: String(body.messageId ?? "") || null, channelId: String(body.channelId ?? "") || null, updatedAt: new Date(),
        }).where(eq(t.christmasTrees.id, id));
      }
      revalidatePath("/christmas");
      return Response.json({ ok: true });
    }

    case "wiki-sync": {
      if (!isAdmin) return err("admins only", 403);
      return done({ result: await syncFromWiki({ dryRun: body.dryRun === true }) });
    }

    case "import": {
      if (!isAdmin) return err("admins only", 403);
      const data = Buffer.from(String(body.file ?? ""), "base64");
      let parsed;
      try { parsed = await parseWorkbook(data); } catch { return err("That file couldn't be read as an Excel workbook."); }
      if (!parsed.flowers.length && !parsed.guild) return err("Nothing found: the workbook needs a FLOWER LIST tab (or CONTRIBUTION / HIST / COMP STATS / GONE).");
      const [row] = await db.insert(t.imports).values({ filename: String(body.filename ?? "upload.xlsx"), createdBy: discordId || null, parsed: parsed.flowers, guild: parsed.guild }).returning({ id: t.imports.id });
      return Response.json({
        ok: true, id: row.id, url: `${siteUrl()}/admin/import/${row.id}`,
        merge: await planImport(parsed.flowers, "merge"), replace: await planImport(parsed.flowers, "replace"),
        guild: parsed.guild ? await planGuild(parsed.guild) : null,
      });
    }

    case "import-apply": {
      if (!isAdmin) return err("admins only", 403);
      const id = Number(body.id), mode = body.mode;
      if (mode !== "merge" && mode !== "replace" && mode !== "discard") return err("mode must be merge, replace or discard");
      const [imp] = await db.select().from(t.imports).where(and(eq(t.imports.id, id), eq(t.imports.status, "preview")));
      if (!imp) return err("That upload was already used or discarded.", 404);
      if (mode === "discard") {
        await db.update(t.imports).set({ status: "discarded" }).where(eq(t.imports.id, id));
        return done();
      }
      const summary: Record<string, unknown> = imp.parsed.length ? await applyImport(imp.parsed, mode) : { flowers: 0, ownersAdded: 0, ownersRemoved: 0, newPlayers: 0 };
      if (imp.guild) summary.guild = await applyGuild(imp.guild);
      await db.update(t.imports).set({ status: "applied", mode, summary }).where(eq(t.imports.id, id));
      return done({ summary });
    }

    case "code-add": {
      // Anyone may post a code from a screenshot in Discord (the bot asks them to confirm first).
      const code = String(body.code ?? "").trim();
      if (!code) return err("code missing");
      const exp = body.expiresAt ? new Date(String(body.expiresAt)) : null;
      const row = {
        code, rewards: body.rewards ? String(body.rewards) : null, expiresAt: exp && !isNaN(+exp) ? exp : null,
        postedBy: body.postedBy ? String(body.postedBy) : null, kind: body.kind === "cdkey" ? "cdkey" : "gift",
        window: body.window ? String(body.window) : null,
      };
      await db.insert(t.codes).values(row).onConflictDoUpdate({ target: t.codes.code, set: row });
      return done();
    }

    case "code-remove": {
      if (!isAdmin) return err("admins only", 403);
      const res = await db.delete(t.codes).where(eq(t.codes.code, String(body.code ?? "").trim())).returning({ id: t.codes.id });
      return done({ removed: res.length });
    }

    case "gcomp-board": {
      // Slots read from Quest-tab screenshots. Only the slots sent change; `replace` clears the rest first.
      const slots = Array.isArray(body.slots) ? (body.slots as Record<string, unknown>[]) : [];
      const by = body.by ? String(body.by).slice(0, 80) : null;
      const rows = slots.map((x) => {
        const slot = Number(x.slot);
        const mins = x.readyInMinutes == null ? null : Number(x.readyInMinutes);
        return {
          slot, label: x.label ? String(x.label).slice(0, 120) : null,
          flowerId: Number.isInteger(Number(x.flowerId)) && x.flowerId != null ? Number(x.flowerId) : null,
          state: ["available", "ongoing", "cooldown"].includes(String(x.state)) ? String(x.state) : "available",
          points: x.points == null ? null : Number(x.points), gold: x.gold === true,
          image: typeof x.image === "string" && x.image.startsWith("data:image/") && x.image.length < 40_000 ? x.image : null,
          readyAt: mins != null && Number.isFinite(mins) ? new Date(Date.now() + mins * 60_000) : null,
          updatedBy: by, updatedAt: new Date(),
        };
      }).filter((r) => Number.isInteger(r.slot) && r.slot >= 1 && r.slot <= 99);
      if (body.replace === true) await db.delete(t.gcompSlots);
      for (const r of rows) {
        await db.insert(t.gcompSlots).values(r).onConflictDoUpdate({ target: t.gcompSlots.slot, set: r });
      }
      return done({ saved: rows.length });
    }

    case "gcomp-result": {
      const id = Number(body.id);
      const r = body.result as Record<string, unknown> | undefined;
      const num = (k: string) => Math.max(0, Math.round(Number(r?.[k]) || 0));
      await db.update(t.gcompBatches).set({
        status: body.error || !r ? "failed" : "done", error: body.error ? String(body.error).slice(0, 300) : null,
        result: r ? { slots: num("slots"), open: num("open"), ongoing: num("ongoing"), cooldown: num("cooldown"), recognised: num("recognised"), unknown: num("unknown"), unreadable: num("unreadable") } : null,
        updatedAt: new Date(),
      }).where(eq(t.gcompBatches.id, id));
      await db.delete(t.gcompShots).where(eq(t.gcompShots.batchId, id));
      return done();
    }

    case "gcomp-labels-done": {
      const list = ids(body.ids).map(Number);
      if (list.length) await db.update(t.gcompLabels).set({ learned: true, image: null }).where(inArray(t.gcompLabels.id, list));
      return Response.json({ ok: true });
    }

    case "gcomp-name": {
      // Name more board slots that show the same picture as a card just named (only label and flower change).
      const slots = (Array.isArray(body.slots) ? body.slots : []).map(Number).filter((n) => Number.isInteger(n) && n >= 1 && n <= 99);
      const label = String(body.label ?? "").slice(0, 120);
      const flowerId = Number.isInteger(Number(body.flowerId)) && body.flowerId != null ? Number(body.flowerId) : null;
      if (slots.length && label) {
        await db.update(t.gcompSlots).set({ label, flowerId, updatedAt: new Date() }).where(inArray(t.gcompSlots.slot, slots));
      }
      return done({ named: slots.length });
    }

    case "upload-result": {
      const id = Number(body.id);
      const cards = Array.isArray(body.cards) ? (body.cards as ScanCard[]).slice(0, 9) : null;
      await db.update(t.uploads).set({
        status: body.error || !cards ? "failed" : "done", result: cards ? { cards } : null,
        error: body.error ? String(body.error).slice(0, 300) : null, image: null, updatedAt: new Date(),
      }).where(eq(t.uploads.id, id));
      return Response.json({ ok: true });
    }

    case "missing-report": {
      const names = (Array.isArray(body.names) ? body.names.map(String) : []).map((s) => s.trim()).filter(Boolean).slice(0, 50);
      if (names.length) await db.insert(t.missingReports).values(names.map((rawName) => ({ rawName, reportedBy: discordId || null, reportedByName: String(body.name ?? "") || null })));
      return Response.json({ ok: true, saved: names.length });
    }
  }

  // Everything below acts for one Discord user.
  if (!/^\d+$/.test(discordId)) return err("discordId missing");

  switch (action) {
    case "link": {
      const server = Number(body.server), name = String(body.name ?? "").trim();
      if (!Number.isInteger(server) || server < 1 || !name) return err("Give your server number and in-game name, e.g. server 12, name Rosie.");
      const p = await getOrCreatePlayer(server, name);
      if (p.discordId && p.discordId !== discordId) return err(`S${p.server}.${p.name} is already linked to another Discord account. Ask a President or Vice President.`, 409);
      await db.update(t.players).set({ discordId: null }).where(eq(t.players.discordId, discordId));
      await db.update(t.players).set({
        discordId, isMember: true, discordName: body.discordName ? String(body.discordName) : null,
        avatarUrl: body.avatarUrl ? String(body.avatarUrl) : null, updatedAt: new Date(),
      }).where(eq(t.players.id, p.id));
      const full = (await getPlayer(p.id))!;
      return done({ player: { id: p.id, name: p.name, server: p.server }, flowers: full.flowers.length });
    }

    case "unlink": {
      await db.update(t.players).set({ discordId: null }).where(eq(t.players.discordId, discordId));
      return done();
    }

    case "own": {
      // Add (or remove) flowers for the caller's linked player, or for any player when an admin names one.
      let playerId: number | null = null;
      if (isAdmin && body.server && body.player) playerId = (await getOrCreatePlayer(Number(body.server), String(body.player))).id;
      else playerId = (await playerByDiscord(discordId))?.id ?? null;
      if (!playerId) return err("Link your in-game name first with /link (or on the website's Me page).", 403);
      const own = body.own !== false;
      const flowerIds = (Array.isArray(body.flowerIds) ? body.flowerIds.map(Number) : []).filter(Number.isInteger);
      for (const n of Array.isArray(body.names) ? body.names.map(String) : []) {
        const id = await findFlower(n);
        if (id) flowerIds.push(id);
      }
      for (const id of new Set(flowerIds)) await setOwner(id, playerId, own, String(body.source ?? "discord"));
      return done({ count: new Set(flowerIds).size });
    }

    case "request": {
      const flowerId = body.flowerId ? Number(body.flowerId) : await findFlower(String(body.name ?? ""));
      const quantity = Number(body.quantity), delivery = String(body.delivery ?? "");
      if (!flowerId) return err(`No flower found matching "${body.name}".`, 404);
      if (!Number.isInteger(quantity) || quantity < 1 || quantity > 1000) return err("quantity must be 1 to 1000");
      if (!["fields", "stalls", "either"].includes(delivery)) return err("delivery must be fields, stalls or either");
      const p = await playerByDiscord(discordId);
      const [row] = await db.insert(t.requests).values({
        flowerId, quantity, delivery, note: body.note ? String(body.note).slice(0, 200) : null,
        requesterDiscordId: discordId, requesterName: p ? `S${p.server}.${p.name}` : String(body.requesterName ?? "Member"),
      }).returning({ id: t.requests.id });
      return done({ id: row.id, flower: await flowerOut(flowerId) });
    }

    case "request-close": {
      const id = Number(body.id);
      const status = body.status === "filled" ? "filled" : "cancelled";
      const where = isAdmin ? eq(t.requests.id, id) : and(eq(t.requests.id, id), eq(t.requests.requesterDiscordId, discordId));
      const res = await db.update(t.requests).set({ status, closedAt: new Date() }).where(where).returning({ id: t.requests.id });
      return res.length ? done() : err("Not your request (or already closed).", 404);
    }
  }
  return err("unknown action", 404);
}
