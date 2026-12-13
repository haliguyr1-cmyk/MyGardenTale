import { recordPageProblem } from "@/lib/problems";

/** The error page reports crashes that happened in a visitor's browser (no login needed, small and capped). */
export async function POST(req: Request) {
  const text = await req.text().catch(() => "");
  if (text.length > 4000) return new Response(null, { status: 413 });
  let body: Record<string, unknown> = {};
  try {
    body = JSON.parse(text);
  } catch {
    return new Response(null, { status: 400 });
  }
  await recordPageProblem({
    where: "browser", path: String(body.path ?? "").split("?")[0], message: String(body.message ?? ""),
    digest: body.digest ? String(body.digest) : undefined, browser: req.headers.get("user-agent") ?? undefined,
  });
  return new Response(null, { status: 204 });
}
