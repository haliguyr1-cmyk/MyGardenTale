import { tierOf } from "@/lib/names";

/** "🩷 30 pts" in the tier's colour; "Green" for flowers that aren't point-tracked. */
export function TierChip({ points, trackable = true }: { points: number | null; trackable?: boolean }) {
  if (!trackable) return <span className="chip border-moss/60 text-xs text-moss">🌿 Green</span>;
  const tier = tierOf(points);
  return (
    <span className="chip text-xs" style={{ borderColor: tier.color, color: tier.color }} title={`${tier.label} tier`}>
      {tier.dot} {points != null ? `${points} pts` : "? pts"}
    </span>
  );
}
