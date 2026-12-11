import { timingSafeEqual } from "node:crypto";
import type { NextRequest } from "next/server";
import { revalidatePath } from "next/cache";
import { syncFromWiki } from "@/lib/wiki";

export const maxDuration = 60;

/** Vercel Cron (vercel.json) calls this once a day with `Authorization: Bearer CRON_SECRET`. */
export async function GET(req: NextRequest) {
  const secret = process.env.CRON_SECRET ?? "";
  const got = req.headers.get("authorization")?.replace(/^Bearer\s+/i, "") ?? "";
  if (secret.length < 16 || got.length !== secret.length || !timingSafeEqual(Buffer.from(got), Buffer.from(secret))) {
    return Response.json({ error: "unauthorized" }, { status: 401 });
  }
  const result = await syncFromWiki();
  revalidatePath("/", "layout");
  return Response.json(result, { status: result.ok ? 200 : 502 });
}
