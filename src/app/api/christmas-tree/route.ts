import { sql } from "drizzle-orm";
import { db, t } from "@/db";
import { getViewer } from "@/lib/session";
import { christmasYear } from "@/lib/christmas";

const MAX_BYTES = 3_500_000;

/**
 * A member sends their decorated tree (a JPEG from the Christmas page). The bot on the PC posts it in the
 * tree channel within about 15 seconds; sending again replaces the picture and the bot edits its post.
 */
export async function POST(req: Request) {
  const v = await getViewer();
  if (!v) return Response.json({ error: "Log in first." }, { status: 401 });
  const form = await req.formData().catch(() => null);
  const file = form?.get("file");
  if (!(file instanceof File) || !file.type.startsWith("image/")) return Response.json({ error: "That isn't a picture." }, { status: 400 });
  if (file.size > MAX_BYTES) return Response.json({ error: "That picture is too big." }, { status: 413 });
  const text = (k: string, max: number) => String(form?.get(k) ?? "").trim().slice(0, max);
  const decorators = text("decorators", 600).split("\n").map((s) => s.trim()).filter(Boolean).slice(0, 30);
  const name = v.player?.name ?? v.session.user?.name ?? decorators[0] ?? "A Queen";
  const image = Buffer.from(await file.arrayBuffer()).toString("base64");
  const row = { name, decorators, note: text("note", 200) || null, image, status: "pending", error: null, updatedAt: new Date() };
  await db.insert(t.christmasTrees).values({ year: christmasYear(), discordId: v.session.discordId, ...row })
    .onConflictDoUpdate({ target: [t.christmasTrees.year, t.christmasTrees.discordId], set: { ...row, createdAt: sql`${t.christmasTrees.createdAt}` } });
  return Response.json({ ok: true });
}
