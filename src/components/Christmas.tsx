"use client";
import { useEffect, useMemo, useState } from "react";
import { ADVENT } from "@/lib/advent";

/** Falling snow over the whole page. Hidden for people who ask for reduced motion. */
export function Snow({ count = 40 }: { count?: number }) {
  const flakes = useMemo(() => Array.from({ length: count }, (_, i) => {
    // Whole-number hash so the server and the browser draw exactly the same flakes.
    const r = (n: number) => {
      let h = Math.imul(i + 1, 0x9e3779b1) ^ Math.imul(n, 0x85ebca6b);
      h = Math.imul(h ^ (h >>> 15), 0x2c1b3c6d);
      return ((h ^ (h >>> 13)) >>> 0) % 1000 / 1000;
    };
    return { left: Math.round(r(1) * 100), size: 4 + Math.round(r(2) * 8), dur: 8 + Math.round(r(3) * 12), delay: -Math.round(r(4) * 20), drift: Math.round((r(5) - 0.5) * 80), opacity: Math.round((0.35 + r(6) * 0.55) * 100) / 100 };
  }), [count]);
  return (
    <div aria-hidden className="snow pointer-events-none fixed inset-0 z-0 overflow-hidden">
      {flakes.map((f, i) => (
        <span key={i} className="flake" style={{
          left: `${f.left}%`, width: f.size, height: f.size, opacity: f.opacity,
          animationDuration: `${f.dur}s`, animationDelay: `${f.delay}s`, ["--drift" as string]: `${f.drift}px`,
        }} />
      ))}
    </div>
  );
}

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

/** 25 doors, one a day in December. Opened doors are remembered on this device. */
export function AdventCalendar({ year }: { year: number }) {
  const now = useNow(60_000);
  const [opened, setOpened] = useState<number[]>([]);
  const [shown, setShown] = useState<number | null>(null);
  const storeKey = `mgt-advent-${year}`;
  useEffect(() => {
    const load = () => {
      try { setOpened(JSON.parse(localStorage.getItem(storeKey) ?? "[]")); } catch { /* ignore */ }
    };
    load();
    window.addEventListener("storage", load);
    return () => window.removeEventListener("storage", load);
  }, [storeKey]);
  const unlocked = (day: number) => now != null && now >= new Date(year, 11, day).getTime();
  const open = (day: number) => {
    setShown(day);
    if (!unlocked(day) || opened.includes(day)) return;
    const next = [...opened, day];
    setOpened(next);
    try { localStorage.setItem(storeKey, JSON.stringify(next)); } catch { /* ignore */ }
  };
  const msg = shown ? ADVENT[shown - 1] : null;
  const daysLeft = shown && now != null ? Math.ceil((new Date(year, 11, shown).getTime() - now) / 86_400_000) : 0;

  return (
    <div className="space-y-3">
      <div className="mx-auto grid max-w-xl grid-cols-5 gap-2 sm:gap-3">
        {ADVENT.map((a, i) => {
          const day = i + 1;
          const isOpen = opened.includes(day) && unlocked(day);
          const ready = unlocked(day);
          return (
            <button key={day} type="button" onClick={() => open(day)}
              aria-label={`December ${day}${ready ? "" : ", locked"}`}
              className={`advent-door relative aspect-square rounded-lg border text-center transition ${
                isOpen ? "border-gold/60 bg-gold/15" : ready ? "border-accent/70 bg-red-900/40 hover:bg-red-800/50" : "border-line bg-black/30 opacity-60"
              } ${shown === day ? "ring-2 ring-gold" : ""} ${day === 25 ? "col-span-1" : ""}`}>
              <span className="absolute left-1.5 top-1 text-[10px] text-muted sm:text-xs">{day}</span>
              <span className="flex h-full items-center justify-center text-2xl sm:text-3xl">{isOpen ? a.icon : ready ? "🎁" : "🔒"}</span>
            </button>
          );
        })}
      </div>
      <div className="panel mx-auto min-h-[5.5rem] max-w-xl text-center" aria-live="polite">
        {!msg && <p className="text-sm text-muted">Tap today&apos;s door to open it.</p>}
        {msg && unlocked(shown!) && (
          <>
            <p className="text-3xl">{msg.icon}</p>
            <p className="h2">{msg.title}</p>
            <p className="text-sm text-parchment/90">{msg.text}</p>
          </>
        )}
        {msg && !unlocked(shown!) && <p className="text-sm text-muted">🔒 No peeking! Door {shown} opens in {daysLeft} day{daysLeft === 1 ? "" : "s"}.</p>}
      </div>
    </div>
  );
}

/** Text box with a character counter, for the card wall. */
export function WishBox({ initial, max }: { initial: string; max: number }) {
  const [text, setText] = useState(initial);
  return (
    <div className="space-y-1">
      <textarea name="text" required maxLength={max} rows={3} value={text} onChange={(e) => setText(e.target.value)}
        placeholder="Merry Christmas, Queens! My flower wish this year is…" className="field resize-none" />
      <div className="text-right text-xs text-muted">{text.length}/{max}</div>
    </div>
  );
}
