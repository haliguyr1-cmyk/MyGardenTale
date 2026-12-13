import "server-only";
import { getSetting, setSetting } from "./settings";

/** A page that crashed, on the server or in someone's browser, kept so admins can see why. */
export type PageProblem = { where: "server" | "browser"; path: string; message: string; digest?: string; browser?: string; at: string };

const clip = (s: unknown, n: number) => String(s ?? "").replace(/\s+/g, " ").trim().slice(0, n);

export async function recordPageProblem(p: Omit<PageProblem, "at">) {
  try {
    const list = (await getSetting<PageProblem[]>("pageProblems")) ?? [];
    const entry: PageProblem = {
      where: p.where, path: clip(p.path, 120), message: clip(p.message, 300),
      digest: p.digest ? clip(p.digest, 40) : undefined, browser: p.browser ? clip(p.browser, 160) : undefined,
      at: new Date().toISOString(),
    };
    await setSetting("pageProblems", [entry, ...list].slice(0, 20));
  } catch {
    // never let error logging cause another error
  }
}
