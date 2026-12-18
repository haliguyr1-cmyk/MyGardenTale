"use client";
import { useEffect, useState } from "react";

const useNow = (ms: number) => {
  const [now, setNow] = useState<number | null>(null);
  useEffect(() => {
    const tick = () => setNow(Date.now());
    tick();
    const id = setInterval(tick, ms);
    return () => clearInterval(id);
  }, [ms]);
  return now;
};

/** Days, hours, minutes and seconds until Christmas morning in the viewer's own time zone. */
export function ChristmasCountdown({ year }: { year: number }) {
  const now = useNow(1000);
  if (now == null) return <div className="h-24" />;
  const target = new Date(year, 11, 25).getTime();
  const end = new Date(year, 11, 26).getTime();
  if (now >= target && now < end) return <p className="display text-3xl text-gold sm:text-4xl">🎄 Merry Christmas! 🎄</p>;
  if (now >= end) return <p className="display text-2xl text-gold">Happy New Year, Queens! ✨</p>;
  const s = Math.floor((target - now) / 1000);
  const parts = [[Math.floor(s / 86400), "days"], [Math.floor(s / 3600) % 24, "hours"], [Math.floor(s / 60) % 60, "minutes"], [s % 60, "seconds"]] as const;
  return (
    <div className="flex justify-center gap-2 sm:gap-4" role="timer" aria-label="Time until Christmas">
      {parts.map(([n, label]) => (
        <div key={label} className="w-[4.5rem] rounded-xl border border-gold/40 bg-black/40 py-2 sm:w-24">
          <div className="display text-3xl text-parchment tabular-nums sm:text-4xl">{String(n).padStart(2, "0")}</div>
          <div className="text-[11px] uppercase tracking-widest text-muted">{label}</div>
        </div>
      ))}
    </div>
  );
}
