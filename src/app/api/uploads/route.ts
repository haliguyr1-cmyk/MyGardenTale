import { and, eq, inArray } from "drizzle-orm";
import { db, t } from "@/db";
import { getViewer } from "@/lib/session";
import { MAX_ACTIVE_UPLOADS } from "@/lib/uploads";

const MAX_BYTES = 3_500_000;

/**
 * A logged-in, linked member uploads one gallery screenshot (the page sends them one at a time, already
 * shrunk to 1080 px wide). It waits here until the bot on the PC reads it.
 */
export async function POST(req: Request) {
  const v = await getViewer();
  if (!v) return Response.json({ error: "Log in first." }, { status: 401 });
  if (!v.player) return Response.json({ error: "Link your in-game name first (top of this page)." }, { status: 403 });
  const form = await req.formData().catch(() => null);
  const file = form?.get("file");
  if (!(file instanceof File) || !file.type.startsWith("image/")) return Response.json({ error: "That isn't a picture." }, { status: 400 });
  if (file.size > MAX_BYTES) return Response.json({ error: "That picture is too big (over 3.5 MB)." }, { status: 413 });
  const active = await db.select({ id: t.uploads.id }).from(t.uploads)
    .where(and(eq(t.uploads.playerId, v.player.id), inArray(t.uploads.status, ["pending", "reading", "done", "failed"])));
  if (active.length >= MAX_ACTIVE_UPLOADS) {
    return Response.json({ error: `You already have ${MAX_ACTIVE_UPLOADS} screenshots waiting. Save or clear them first.` }, { status: 429 });
  }
  const image = Buffer.from(await file.arrayBuffer()).toString("base64");
  const [row] = await db.insert(t.uploads).values({ playerId: v.player.id, image }).returning({ id: t.uploads.id });
  return Response.json({ ok: true, id: row.id });
}
