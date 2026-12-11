import { getViewer } from "@/lib/session";
import { exportWorkbook } from "@/lib/export";

/** Admins: the whole flower database as Excel, in the old sheet's layout (re-importable). */
export async function GET() {
  const v = await getViewer();
  if (!v?.isAdmin) return new Response("Admins only", { status: 403 });
  const buf = await exportWorkbook();
  const date = new Date().toISOString().slice(0, 10);
  return new Response(new Uint8Array(buf), {
    headers: {
      "Content-Type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
      "Content-Disposition": `attachment; filename="MGT flowers ${date}.xlsx"`,
    },
  });
}
