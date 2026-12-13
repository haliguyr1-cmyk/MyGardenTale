import type { Instrumentation } from "next";

/** Server-side crashes (pages, actions, API routes): record them for the Admin page. */
export const onRequestError: Instrumentation.onRequestError = async (error, request, context) => {
  if (process.env.NEXT_RUNTIME !== "nodejs") return;
  const e = error as Error & { digest?: string };
  // "Not found" and redirects are thrown on purpose; they aren't crashes.
  if (e?.digest?.startsWith("NEXT_") || e?.message === "NEXT_REDIRECT") return;
  const { recordPageProblem } = await import("@/lib/problems");
  await recordPageProblem({
    where: "server", path: `${request.method} ${request.path.split("?")[0]} (${context.routeType})`,
    message: `${e?.name ?? "Error"}: ${e?.message ?? String(error)}`, digest: e?.digest,
  });
};
