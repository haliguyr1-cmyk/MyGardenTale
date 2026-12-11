"use client";
import { useMemo, useState } from "react";

/** Searchable checklist of flowers; ticked ones are submitted as flowerId fields. */
export function FlowerPicker({ flowers }: { flowers: { id: number; name: string; imageUrl: string | null }[] }) {
  const [q, setQ] = useState("");
  const [picked, setPicked] = useState<Set<number>>(new Set());
  const shown = useMemo(() => {
    const n = q.trim().toLowerCase();
    return flowers.filter((f) => !n || f.name.toLowerCase().includes(n)).slice(0, 200);
  }, [flowers, q]);
  const toggle = (id: number) => setPicked((s) => { const x = new Set(s); if (x.has(id)) x.delete(id); else x.add(id); return x; });
  return (
    <div className="space-y-3">
      {[...picked].map((id) => <input key={id} type="hidden" name="flowerId" value={id} />)}
      <div className="flex flex-wrap items-center gap-2">
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search flowers…" className="field max-w-sm py-1.5" />
        <span className="text-sm text-muted">{picked.size} ticked</span>
        <button className="btn ml-auto" disabled={!picked.size}>Save {picked.size || ""}</button>
      </div>
      <ul className="grid max-h-96 grid-cols-1 gap-1 overflow-y-auto sm:grid-cols-2 lg:grid-cols-3">
        {shown.map((f) => (
          <li key={f.id}>
            <label className={`flex cursor-pointer items-center gap-2 rounded-md px-2 py-1 text-sm hover:bg-white/5 ${picked.has(f.id) ? "bg-accent/15" : ""}`}>
              <input type="checkbox" checked={picked.has(f.id)} onChange={() => toggle(f.id)} />
              {f.imageUrl ? <img src={f.imageUrl} alt="" className="h-7 w-7 object-contain" loading="lazy" referrerPolicy="no-referrer" /> : <span className="w-7 text-center">🌸</span>}
              {f.name}
            </label>
          </li>
        ))}
      </ul>
      {flowers.length > shown.length && !q && <p className="text-xs text-muted">Showing the first 200: search to find the rest.</p>}
    </div>
  );
}
