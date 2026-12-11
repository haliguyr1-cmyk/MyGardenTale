import { and, count, eq } from "drizzle-orm";
import { db, t } from "@/db";
import { getViewer } from "@/lib/session";
import { MAX_GCOMP_SHOTS } from "@/lib/gcomp";

const MAX_BYTES = 3_500_000;

/**
 * Admins and moderators post G-Comp Quest-tab screenshots from the G-Comp page, one per request (already
 * shrunk by the page). The first one opens a batch; `finish` hands the batch to the bot, which reads all the
 * screenshots together (like /gcomp_scan in Discord) and saves the board.
 */
export async function POST(req: Request) {
  const v = await getViewer();
  if (!v) return Response.json({ error: "Log in first." }, { status: 401 });
  if (!v.isMod) return Response.json({ error: "Only admins and moderators can post the G-Comp board." }, { status: 403 });
  const form = await req.formData().catch(() => null);
  if (!form) return Response.json({ error: "Nothing was sent." }, { status: 400 });
  const by = v.player?.name ?? v.session.user?.name ?? "website";
  let batchId = Number(form.get("batch")) || null;
  if (batchId) {
    const [b] = await db.select({ status: t.gcompBatches.status }).from(t.gcompBatches).where(eq(t.gcompBatches.id, batchId));
    if (b?.status !== "open") return Response.json({ error: "That upload was already sent. Start again." }, { status: 409 });
  }

  if (form.get("finish")) {
    if (!batchId) return Response.json({ error: "No screenshots were uploaded." }, { status: 400 });
    const [{ n }] = await db.select({ n: count() }).from(t.gcompShots).where(eq(t.gcompShots.batchId, batchId));
    await db.update(t.gcompBatches).set({ status: n ? "pending" : "failed", error: n ? null : "No screenshots.", updatedAt: new Date() })
      .where(and(eq(t.gcompBatches.id, batchId), eq(t.gcompBatches.status, "open")));
    return Response.json({ ok: true, batch: batchId });
  }

  const file = form.get("file");
  if (!(file instanceof File) || !file.type.startsWith("image/")) return Response.json({ error: "That isn't a picture." }, { status: 400 });
  if (file.size > MAX_BYTES) return Response.json({ error: "That picture is too big (over 3.5 MB)." }, { status: 413 });
  if (!batchId) {
    const [b] = await db.insert(t.gcompBatches).values({ by }).returning({ id: t.gcompBatches.id });
    batchId = b.id;
  } else {
    const [{ n }] = await db.select({ n: count() }).from(t.gcompShots).where(eq(t.gcompShots.batchId, batchId));
    if (n >= MAX_GCOMP_SHOTS) return Response.json({ error: `At most ${MAX_GCOMP_SHOTS} screenshots per board.` }, { status: 429 });
  }
  const image = Buffer.from(await file.arrayBuffer()).toString("base64");
  await db.insert(t.gcompShots).values({ batchId, image });
  return Response.json({ ok: true, batch: batchId });
}
