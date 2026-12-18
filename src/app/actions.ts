"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import { and, eq, inArray, isNull } from "drizzle-orm";
import { db, t } from "@/db";
import { signIn, signOut } from "@/auth";
import { requireAdmin, requireMod, requireViewer } from "@/lib/session";
import { addExtraAdmin, removeExtraAdmin } from "@/lib/admins";
import { findFlower, getOrCreatePlayer, setOwner } from "@/lib/data";
import { parseWorkbook } from "@/lib/excel";
import { applyImport, type ImportMode } from "@/lib/import";
import { applyGuild } from "@/lib/guild-import";
import { syncFromWiki } from "@/lib/wiki";
import { christmasYear, deleteWish, saveWish, WISH_MAX } from "@/lib/christmas";

const str = (v: FormDataEntryValue | null) => String(v ?? "").trim();
const int = (v: FormDataEntryValue | null) => {
  const n = Number(str(v));
  return str(v) !== "" && Number.isFinite(n) ? Math.round(n) : null;
};
const refresh = () => revalidatePath("/", "layout");

export async function loginWithDiscord() {
  await signIn("discord", { redirectTo: "/" });
}
export async function logout() {
  await signOut({ redirectTo: "/" });
}

/** Link your Discord account to your in-game name (server + name). Claims an existing player or makes one. */
export async function linkPlayer(formData: FormData) {
  const v = await requireViewer();
  const server = int(formData.get("server"));
  const name = str(formData.get("name"));
  if (!server || server < 1 || !name) redirect("/me?error=missing");
  if (v.player) await db.update(t.players).set({ discordId: null }).where(eq(t.players.id, v.player.id));
  const p = await getOrCreatePlayer(server, name);
  if (p.discordId && p.discordId !== v.session.discordId) redirect("/me?error=taken");
  await db.update(t.players).set({ discordId: v.session.discordId, isMember: true, updatedAt: new Date() }).where(eq(t.players.id, p.id));
  refresh();
  redirect("/me");
}

/** Mark a flower as owned / not owned. Your own player, or anyone's if you're an admin. */
export async function toggleOwner(formData: FormData) {
  const v = await requireViewer();
  const flowerId = int(formData.get("flowerId"));
  const playerId = int(formData.get("playerId")) ?? v.player?.id ?? null;
  if (!flowerId || !playerId) return;
  if (playerId !== v.player?.id && !v.isAdmin) throw new Error("You can only change your own flowers");
  await setOwner(flowerId, playerId, formData.get("own") === "1", "site");
  refresh();
}

/** Add several flowers at once from the Me page (picked from the list). */
export async function addMyFlowers(formData: FormData) {
  const v = await requireViewer();
  if (!v.player) redirect("/me");
  for (const id of formData.getAll("flowerId").map((x) => Number(x)).filter(Number.isFinite)) await setOwner(id, v.player.id, true, "site");
  refresh();
}

export async function createRequest(formData: FormData) {
  const v = await requireViewer();
  const flowerId = int(formData.get("flowerId"));
  const quantity = int(formData.get("quantity"));
  const delivery = str(formData.get("delivery"));
  if (!flowerId || !quantity || quantity < 1 || quantity > 1000 || !["fields", "stalls", "either"].includes(delivery)) return;
  await db.insert(t.requests).values({
    flowerId, quantity, delivery, note: str(formData.get("note")) || null,
    requesterDiscordId: v.session.discordId,
    requesterName: v.player ? `S${v.player.server}.${v.player.name}` : v.session.user?.name ?? "Member",
  });
  refresh();
}

export async function closeRequest(formData: FormData) {
  const v = await requireViewer();
  const id = int(formData.get("id"));
  if (!id) return;
  const status = str(formData.get("status")) === "filled" ? "filled" : "cancelled";
  const where = v.isAdmin ? eq(t.requests.id, id) : and(eq(t.requests.id, id), eq(t.requests.requesterDiscordId, v.session.discordId));
  await db.update(t.requests).set({ status, closedAt: new Date(), filledBy: status === "filled" ? str(formData.get("filledBy")) || null : null }).where(where);
  refresh();
}

// ---------------- admin ----------------

export async function addCode(formData: FormData) {
  const v = await requireAdmin();
  const code = str(formData.get("code"));
  if (!code) return;
  const hours = int(formData.get("hours"));
  const expiresAt = hours && hours > 0 ? new Date(Date.now() + hours * 3600_000) : null;
  const row = { code, rewards: str(formData.get("rewards")) || null, expiresAt, postedBy: v.session.user?.name ?? null };
  await db.insert(t.codes).values(row).onConflictDoUpdate({ target: t.codes.code, set: row });
  refresh();
}

export async function removeCode(formData: FormData) {
  await requireAdmin();
  const id = int(formData.get("id"));
  if (id) await db.delete(t.codes).where(eq(t.codes.id, id));
  refresh();
}

export async function runWikiSync() {
  await requireAdmin();
  await syncFromWiki();
  refresh();
}

export async function uploadImport(formData: FormData) {
  const v = await requireAdmin();
  const file = formData.get("file");
  if (!(file instanceof File) || !file.size) redirect("/admin?error=nofile");
  let parsed;
  try {
    parsed = await parseWorkbook(Buffer.from(await file.arrayBuffer()));
  } catch {
    redirect("/admin?error=badfile");
  }
  if (!parsed.flowers.length && !parsed.guild) redirect("/admin?error=empty");
  const [row] = await db.insert(t.imports).values({ filename: file.name, createdBy: v.session.discordId, parsed: parsed.flowers, guild: parsed.guild }).returning({ id: t.imports.id });
  redirect(`/admin/import/${row.id}`);
}

export async function finishImport(formData: FormData) {
  await requireAdmin();
  const id = int(formData.get("id"));
  const mode = str(formData.get("mode")) as ImportMode | "discard";
  if (!id) return;
  const [imp] = await db.select().from(t.imports).where(and(eq(t.imports.id, id), eq(t.imports.status, "preview")));
  if (!imp) redirect("/admin");
  if (mode === "discard") {
    await db.update(t.imports).set({ status: "discarded" }).where(eq(t.imports.id, id));
    redirect("/admin");
  }
  if (mode !== "merge" && mode !== "replace") return;
  if (mode === "replace" && str(formData.get("confirm")) !== "REPLACE") redirect(`/admin/import/${id}?error=confirm`);
  const summary: Record<string, unknown> = imp.parsed.length ? await applyImport(imp.parsed, mode) : { flowers: 0, ownersAdded: 0, ownersRemoved: 0, newPlayers: 0 };
  if (imp.guild) summary.guild = await applyGuild(imp.guild);
  await db.update(t.imports).set({ status: "applied", mode, summary }).where(eq(t.imports.id, id));
  refresh();
  redirect(`/admin?imported=${id}`);
}

/** Fix a flower by hand: points, greens flag, or point a sheet-only flower at its wiki page name. */
export async function editFlower(formData: FormData) {
  await requireAdmin();
  const id = int(formData.get("id"));
  if (!id) return;
  const pts = str(formData.get("points"));
  await db.update(t.flowers).set({
    points: pts === "" ? null : Number(pts),
    trackable: formData.get("trackable") === "1",
    updatedAt: new Date(),
  }).where(eq(t.flowers.id, id));
  refresh();
}

/** A sheet-only name is really this other flower: move its owners and requests over, keep the name as an alias. */
export async function mergeFlowerInto(formData: FormData) {
  await requireAdmin();
  const from = int(formData.get("id"));
  const into = int(formData.get("into"));
  if (!from || !into || from === into) return;
  const [src] = await db.select().from(t.flowers).where(and(eq(t.flowers.id, from), isNull(t.flowers.wikiTitle)));
  if (!src) return;
  const owners = await db.select().from(t.flowerOwners).where(eq(t.flowerOwners.flowerId, from));
  for (const o of owners) await setOwner(into, o.playerId, true, o.source);
  await db.update(t.requests).set({ flowerId: into }).where(eq(t.requests.flowerId, from));
  await db.update(t.flowerAliases).set({ flowerId: into }).where(eq(t.flowerAliases.flowerId, from));
  const { canonicalKey } = await import("@/lib/names");
  await db.insert(t.flowerAliases).values({ key: canonicalKey(src.name), name: src.name, flowerId: into, source: "admin" })
    .onConflictDoUpdate({ target: t.flowerAliases.key, set: { flowerId: into } });
  const [dst] = await db.select().from(t.flowers).where(eq(t.flowers.id, into));
  if (dst && dst.points == null && src.points != null) await db.update(t.flowers).set({ points: src.points }).where(eq(t.flowers.id, into));
  await db.delete(t.flowers).where(eq(t.flowers.id, from));
  refresh();
}

export async function clearMissingReports() {
  await requireAdmin();
  await db.delete(t.missingReports);
  refresh();
}

export async function unlinkPlayer(formData: FormData) {
  await requireAdmin();
  const id = int(formData.get("id"));
  if (id) await db.update(t.players).set({ discordId: null }).where(eq(t.players.id, id));
  refresh();
}

export async function grantAdmin(formData: FormData) {
  const v = await requireAdmin();
  const id = String(formData.get("playerId") ?? "");
  const [p] = await db.select().from(t.players).where(eq(t.players.id, int(id) ?? -1));
  if (p?.discordId) await addExtraAdmin(p.discordId, `S${p.server}.${p.name}`, v.session.user?.name ?? "website");
  refresh();
}

export async function revokeAdmin(formData: FormData) {
  await requireAdmin();
  await removeExtraAdmin(String(formData.get("id") ?? ""));
  refresh();
}

/** Save the flowers ticked on the screenshot review (Me page) and close that batch of uploads. */
export async function saveGalleryReview(formData: FormData) {
  const v = await requireViewer();
  if (!v.player) redirect("/me");
  const ids = formData.getAll("flowerId").map(Number).filter(Number.isInteger);
  for (const id of ids) await setOwner(id, v.player.id, true, "scan");
  if (formData.get("report") === "1") {
    const names = formData.getAll("unknown").map((x) => String(x).trim()).filter(Boolean).slice(0, 50);
    if (names.length) await db.insert(t.missingReports).values(names.map((rawName) => ({ rawName, reportedBy: v.session.discordId, reportedByName: v.player!.name })));
  }
  await db.update(t.uploads).set({ status: "applied", updatedAt: new Date() })
    .where(and(eq(t.uploads.playerId, v.player.id), inArray(t.uploads.status, ["done", "failed"])));
  refresh();
  redirect(`/me?saved=${ids.length}`);
}

/** Throw away the current batch of screenshots (waiting ones too). */
export async function discardUploads() {
  const v = await requireViewer();
  if (!v.player) redirect("/me");
  await db.update(t.uploads).set({ status: "discarded", image: null, updatedAt: new Date() })
    .where(and(eq(t.uploads.playerId, v.player.id), inArray(t.uploads.status, ["pending", "reading", "done", "failed"])));
  refresh();
}

/** A moderator names an unknown card on the G-Comp board; the bot learns the picture and names its copies. */
export async function nameGcompSlot(formData: FormData) {
  const v = await requireMod();
  const slot = int(formData.get("slot"));
  const typed = str(formData.get("name")).replace(/^harvest\s+/i, "").trim().slice(0, 100);
  if (!slot || !typed) return;
  const [row] = await db.select().from(t.gcompSlots).where(eq(t.gcompSlots.slot, slot));
  if (!row) return;
  const flowerId = await findFlower(typed);
  const [flower] = flowerId ? await db.select({ name: t.flowers.name }).from(t.flowers).where(eq(t.flowers.id, flowerId)) : [];
  const name = flower?.name ?? typed;
  const label = flowerId ? `Harvest ${name}` : name;
  await db.update(t.gcompSlots).set({ label, flowerId: flowerId ?? null, updatedBy: v.player?.name ?? v.session.user?.name ?? null, updatedAt: new Date() })
    .where(eq(t.gcompSlots.slot, slot));
  if (row.image) {
    await db.insert(t.gcompLabels).values({ slot, name, flowerId: flowerId ?? null, image: row.image, by: v.player?.name ?? v.session.user?.name ?? null });
  }
  refresh();
}

// ---------------- christmas ----------------

/** Hang (or replace) your card on the Christmas card wall. */
export async function postWish(formData: FormData) {
  const v = await requireViewer();
  const text = str(formData.get("text")).slice(0, WISH_MAX);
  if (!text) return;
  const name = v.player ? v.player.name : v.session.user?.name ?? "A Queen";
  await saveWish(christmasYear(), {
    discordId: v.session.discordId, name, avatarUrl: v.player?.avatarUrl ?? v.session.user?.image ?? null,
    text, at: new Date().toISOString(),
  });
  revalidatePath("/christmas");
}

/** Take a card down: your own, or anyone's if you're an admin. */
export async function removeWish(formData: FormData) {
  const v = await requireViewer();
  const discordId = str(formData.get("discordId"));
  if (discordId !== v.session.discordId && !v.isAdmin) return;
  await deleteWish(christmasYear(), discordId);
  revalidatePath("/christmas");
}
