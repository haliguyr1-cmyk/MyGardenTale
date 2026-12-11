import Link from "next/link";
import { DELIVERY, openRequests } from "@/lib/data";
import { requireViewer } from "@/lib/session";
import { FlowerImage } from "@/components/FlowerImage";
import { TierChip } from "@/components/TierChip";
import { closeRequest } from "@/app/actions";

export const metadata = { title: "Requests" };

/** Open flower requests (from the website or /flower_request in Discord). */
export default async function RequestsPage() {
  const viewer = await requireViewer();
  const list = await openRequests();
  return (
    <div className="space-y-4">
      <div>
        <h1 className="h1">Flower Requests</h1>
        <p className="text-sm text-muted">Request a flower from its page, or with <code>/flower_request</code> in Discord. Have one to spare? Reach out to the requester.</p>
      </div>
      {list.length === 0 && <p className="panel text-sm text-muted">No open requests.</p>}
      <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {list.map((r) => {
          const own = r.requesterDiscordId === viewer.session.discordId;
          return (
            <li key={r.id} className="panel flex gap-3">
              <Link href={`/flowers/${r.slug}`} className="shrink-0"><FlowerImage src={r.imageUrl} alt={r.flowerName} className="h-20 w-20" /></Link>
              <div className="min-w-0 flex-1 space-y-1 text-sm">
                <Link href={`/flowers/${r.slug}`} className="link font-semibold">{r.flowerName}</Link>
                <div className="flex flex-wrap gap-1"><TierChip points={r.points} /><span className="chip text-xs">× {r.quantity}</span><span className="chip text-xs">{DELIVERY[r.delivery]}</span></div>
                <div className="text-muted">by {r.requesterName} · {r.createdAt.toLocaleDateString("en-CA")}</div>
                {r.note && <div className="italic">“{r.note}”</div>}
                {(own || viewer.isAdmin) && (
                  <div className="flex gap-2 pt-1">
                    <form action={closeRequest}><input type="hidden" name="id" value={r.id} /><input type="hidden" name="status" value="filled" /><button className="btn-ghost">✓ Filled</button></form>
                    <form action={closeRequest}><input type="hidden" name="id" value={r.id} /><input type="hidden" name="status" value="cancelled" /><button className="btn-ghost">Cancel</button></form>
                  </div>
                )}
              </div>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
