"use client";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { ADVENT, type AdventOrnament } from "@/lib/advent";

/*
 * Decorate the guild Christmas tree: pick an ornament (or a photo), tap the tree to hang it,
 * drag to move, tap to resize / rotate / remove, then save the tree as a picture for Discord.
 * Everything is drawn on one canvas, so the saved picture is exactly what's on screen.
 * The tree is kept on this device (localStorage) so leaving the page doesn't lose it.
 */

const W = 600, H = 800; // logical canvas size; the canvas scales to fit the screen

type Bauble = { id: string; label: string; base: string; light: string; dark: string };
const BAUBLES: Bauble[] = [
  { id: "ruby", label: "Ruby Red", base: "#c0182f", light: "#ff7586", dark: "#5c0614" },
  { id: "gold", label: "Gold", base: "#d4a72c", light: "#fff0a8", dark: "#6b4c06" },
  { id: "emerald", label: "Emerald", base: "#13854d", light: "#6ff0ac", dark: "#04331b" },
  { id: "sapphire", label: "Sapphire", base: "#2a4fbf", light: "#9cb8ff", dark: "#0c1a4d" },
  { id: "rose", label: "Rose", base: "#d4748a", light: "#ffd1dc", dark: "#6b2236" },
  { id: "amethyst", label: "Amethyst", base: "#7442b0", light: "#d4b0ff", dark: "#2b1147" },
  { id: "silver", label: "Silver", base: "#a3acb8", light: "#ffffff", dark: "#3d4450" },
];
/** Always available; the rest come from the advent calendar, one a day. */
const STARTERS: AdventOrnament[] = ["ruby", "gold", "emerald", "sapphire"].map((id) => ({ type: "bauble", id }));
const SIZES = { S: 15, M: 21, L: 29 } as const;
type Size = keyof typeof SIZES;
const DOTS = ["#e0303f", "#d4a72c", "#16a35f", "#3a6ee8", "#d4748a", "#8f55d6", "#e07a1f", "#1fb5c9"];

type Kind = AdventOrnament | { type: "photo"; photoId: string; style: "circle" | "cutout" };
type Ornament = { id: number; kind: Kind; x: number; y: number; size: Size; rot: number; by: string; note: string };
type Saved = { ornaments: Ornament[]; photos: Record<string, string>; name: string; note: string; lights: boolean; snow: boolean; tags: boolean };

const label = (k: Kind) => (k.type === "bauble" ? BAUBLES.find((b) => b.id === k.id)?.label ?? "Ornament" : k.type === "emoji" ? k.char : "Photo");
const pickedName = (k: Kind) => (k.type === "emoji" ? ADVENT.find((a) => a.ornament.type === "emoji" && a.ornament.char === k.char)?.name ?? k.char : label(k));
const dotFor = (name: string) => DOTS[[...name].reduce((h, c) => (h * 31 + c.charCodeAt(0)) >>> 0, 7) % DOTS.length];

/** A repeatable pseudo-random sequence, so the tree looks the same every time. */
function seeded(seed: number) {
  let s = seed >>> 0;
  return () => ((s = (Math.imul(s, 1664525) + 1013904223) >>> 0) / 4294967296);
}

// ---------------------------------------------------------------- drawing

function drawBauble(ctx: CanvasRenderingContext2D, b: Bauble, r: number) {
  // cap and hook
  ctx.strokeStyle = "#c9a227"; ctx.lineWidth = Math.max(1.2, r * 0.09);
  ctx.beginPath(); ctx.arc(0, -r - r * 0.42, r * 0.16, 0, Math.PI * 2); ctx.stroke();
  const cap = ctx.createLinearGradient(-r * 0.3, 0, r * 0.3, 0);
  cap.addColorStop(0, "#8a6a12"); cap.addColorStop(0.5, "#ffe38a"); cap.addColorStop(1, "#8a6a12");
  ctx.fillStyle = cap; ctx.fillRect(-r * 0.28, -r - r * 0.28, r * 0.56, r * 0.34);
  // ball
  const g = ctx.createRadialGradient(-r * 0.35, -r * 0.4, r * 0.1, 0, 0, r);
  g.addColorStop(0, b.light); g.addColorStop(0.45, b.base); g.addColorStop(1, b.dark);
  ctx.fillStyle = g; ctx.beginPath(); ctx.arc(0, 0, r, 0, Math.PI * 2); ctx.fill();
  // gold wavy band and sparkles
  ctx.save(); ctx.beginPath(); ctx.arc(0, 0, r, 0, Math.PI * 2); ctx.clip();
  ctx.strokeStyle = "rgba(255,226,140,0.9)"; ctx.lineWidth = Math.max(1, r * 0.07);
  for (const yOff of [-0.1, 0.25]) {
    ctx.beginPath();
    for (let x = -r; x <= r; x += 2) { const y = r * yOff + Math.sin((x / r) * Math.PI * 2.5) * r * 0.08; if (x === -r) ctx.moveTo(x, y); else ctx.lineTo(x, y); }
    ctx.stroke();
  }
  ctx.fillStyle = "rgba(255,240,200,0.95)";
  for (const [sx, sy] of [[-0.45, 0.05], [0.4, 0.1], [0.1, 0.5], [-0.15, -0.45], [0.55, -0.35]]) {
    ctx.beginPath(); ctx.arc(sx * r, sy * r, Math.max(0.8, r * 0.05), 0, Math.PI * 2); ctx.fill();
  }
  ctx.restore();
  // shine
  ctx.fillStyle = "rgba(255,255,255,0.55)";
  ctx.beginPath(); ctx.ellipse(-r * 0.38, -r * 0.42, r * 0.2, r * 0.12, -0.6, 0, Math.PI * 2); ctx.fill();
}

function drawPhoto(ctx: CanvasRenderingContext2D, img: HTMLImageElement, r: number, style: "circle" | "cutout") {
  if (style === "cutout") {
    const s = (r * 2.6) / Math.max(img.width, img.height);
    ctx.drawImage(img, (-img.width * s) / 2, (-img.height * s) / 2, img.width * s, img.height * s);
    return;
  }
  ctx.strokeStyle = "#c9a227"; ctx.lineWidth = Math.max(1.2, r * 0.09);
  ctx.beginPath(); ctx.arc(0, -r - r * 0.42, r * 0.16, 0, Math.PI * 2); ctx.stroke();
  ctx.fillStyle = "#d4a72c"; ctx.fillRect(-r * 0.28, -r - r * 0.28, r * 0.56, r * 0.34);
  ctx.save(); ctx.beginPath(); ctx.arc(0, 0, r, 0, Math.PI * 2); ctx.clip();
  const side = Math.min(img.width, img.height);
  ctx.drawImage(img, (img.width - side) / 2, (img.height - side) / 2, side, side, -r, -r, r * 2, r * 2);
  ctx.restore();
  ctx.strokeStyle = "#e8c35a"; ctx.lineWidth = Math.max(1.5, r * 0.12);
  ctx.beginPath(); ctx.arc(0, 0, r, 0, Math.PI * 2); ctx.stroke();
}

function drawOrnament(ctx: CanvasRenderingContext2D, o: Ornament, photos: Map<string, HTMLImageElement>) {
  const r = SIZES[o.size];
  ctx.save(); ctx.translate(o.x, o.y); ctx.rotate((o.rot * Math.PI) / 180);
  ctx.shadowColor = "rgba(0,0,0,0.45)"; ctx.shadowBlur = 6; ctx.shadowOffsetY = 2;
  if (o.kind.type === "bauble") { const id = o.kind.id; drawBauble(ctx, BAUBLES.find((b) => b.id === id) ?? BAUBLES[0], r); }
  else if (o.kind.type === "emoji") { ctx.font = `${r * 2.1}px "Apple Color Emoji","Segoe UI Emoji","Noto Color Emoji",sans-serif`; ctx.textAlign = "center"; ctx.textBaseline = "middle"; ctx.fillText(o.kind.char, 0, r * 0.1); }
  else { const img = photos.get(o.kind.photoId); if (img) drawPhoto(ctx, img, r, o.kind.style); }
  ctx.restore();
}

function drawTag(ctx: CanvasRenderingContext2D, o: Ornament) {
  const r = SIZES[o.size];
  ctx.save();
  ctx.font = "600 12px Lora, Georgia, serif";
  const w = ctx.measureText(o.by).width + 12, y = o.y + r + 6;
  ctx.fillStyle = "rgba(20,12,6,0.8)"; ctx.beginPath(); ctx.roundRect(o.x - w / 2, y, w, 18, 9); ctx.fill();
  ctx.fillStyle = "#f0e6c8"; ctx.textAlign = "center"; ctx.textBaseline = "middle"; ctx.fillText(o.by, o.x, y + 9.5);
  ctx.restore();
}

/** The tree, room and presents: drawn once into an offscreen canvas. */
function drawScene(ctx: CanvasRenderingContext2D) {
  const rand = seeded(2026);
  const bg = ctx.createRadialGradient(W / 2, H * 0.35, 40, W / 2, H * 0.45, H * 0.8);
  bg.addColorStop(0, "#4a2f17"); bg.addColorStop(0.55, "#24150a"); bg.addColorStop(1, "#0d0804");
  ctx.fillStyle = bg; ctx.fillRect(0, 0, W, H);
  // window with a snowy night on the left, a warm lamp glow on the right
  ctx.fillStyle = "#0b1630"; ctx.fillRect(28, 90, 120, 210);
  ctx.fillStyle = "rgba(255,255,255,0.75)";
  for (let i = 0; i < 40; i++) { ctx.beginPath(); ctx.arc(30 + rand() * 116, 92 + rand() * 206, 0.6 + rand() * 1.4, 0, Math.PI * 2); ctx.fill(); }
  ctx.strokeStyle = "#3b2412"; ctx.lineWidth = 6; ctx.strokeRect(28, 90, 120, 210);
  ctx.beginPath(); ctx.moveTo(88, 90); ctx.lineTo(88, 300); ctx.moveTo(28, 195); ctx.lineTo(148, 195); ctx.stroke();
  const lamp = ctx.createRadialGradient(540, 330, 5, 540, 330, 160);
  lamp.addColorStop(0, "rgba(255,200,120,0.45)"); lamp.addColorStop(1, "rgba(255,200,120,0)");
  ctx.fillStyle = lamp; ctx.fillRect(360, 150, 240, 360);
  // floor and tree skirt
  ctx.fillStyle = "#1a0f07"; ctx.fillRect(0, 640, W, H - 640);
  ctx.fillStyle = "#7d1420"; ctx.beginPath(); ctx.ellipse(W / 2, 700, 230, 52, 0, 0, Math.PI * 2); ctx.fill();
  ctx.strokeStyle = "#e8e0d0"; ctx.lineWidth = 5; ctx.stroke();
  // trunk
  ctx.fillStyle = "#4a2a12"; ctx.fillRect(W / 2 - 24, 610, 48, 80);
  // tiers, bottom first so the upper ones overlap
  const cx = W / 2;
  const tiers = [0, 1, 2, 3, 4].map((i) => ({ top: 95 + i * 92, bottom: 255 + i * 92, hw: 80 + i * 46 }));
  for (let i = tiers.length - 1; i >= 0; i--) {
    const { top, bottom, hw } = tiers[i];
    const g = ctx.createLinearGradient(cx - hw, top, cx + hw, bottom);
    g.addColorStop(0, "#2f6b34"); g.addColorStop(0.5, "#1d4d24"); g.addColorStop(1, "#0d2a12");
    ctx.fillStyle = g;
    ctx.beginPath(); ctx.moveTo(cx, top);
    ctx.quadraticCurveTo(cx - hw * 0.45, top + (bottom - top) * 0.55, cx - hw, bottom);
    const scallops = 6 + i * 2, step = (hw * 2) / scallops;
    for (let s = 0; s < scallops; s++) { const x0 = cx - hw + s * step; ctx.quadraticCurveTo(x0 + step / 2, bottom + 16, x0 + step, bottom); }
    ctx.quadraticCurveTo(cx + hw * 0.45, top + (bottom - top) * 0.55, cx, top);
    ctx.fill();
    // needles
    for (let n = 0; n < 260 + i * 120; n++) {
      const ty = top + 12 + rand() * (bottom - top - 4), frac = (ty - top) / (bottom - top), half = hw * Math.pow(frac, 0.85) * 0.95;
      const x = cx + (rand() * 2 - 1) * half;
      ctx.strokeStyle = rand() > 0.5 ? "rgba(120,190,110,0.35)" : "rgba(10,40,15,0.5)";
      ctx.lineWidth = 1.2; ctx.beginPath(); ctx.moveTo(x, ty); ctx.lineTo(x + (rand() - 0.5) * 10, ty + 4 + rand() * 6); ctx.stroke();
    }
  }
  // gold garland swags
  ctx.strokeStyle = "rgba(232,195,90,0.85)"; ctx.lineWidth = 3; ctx.setLineDash([2, 5]); ctx.lineCap = "round";
  for (const t of tiers) {
    const y = t.top + (t.bottom - t.top) * 0.72, half = t.hw * 0.78;
    ctx.beginPath(); ctx.moveTo(cx - half, y - 10); ctx.quadraticCurveTo(cx, y + 34, cx + half, y - 10); ctx.stroke();
  }
  ctx.setLineDash([]);
  // presents
  const gifts: [number, number, number, number, string, string][] = [
    [148, 640, 82, 62, "#a3182a", "#e8c35a"], [232, 662, 66, 48, "#c9a227", "#a3182a"], [372, 650, 74, 56, "#18603a", "#e8c35a"], [440, 628, 60, 80, "#e8dcc4", "#a3182a"],
  ];
  for (const [x, y, w, h, c, rib] of gifts) {
    ctx.fillStyle = c; ctx.fillRect(x, y, w, h);
    ctx.fillStyle = "rgba(0,0,0,0.18)"; ctx.fillRect(x + w * 0.62, y, w * 0.38, h);
    ctx.fillStyle = rib; ctx.fillRect(x + w / 2 - 5, y, 10, h); ctx.fillRect(x, y + h * 0.35, w, 9);
    ctx.beginPath(); ctx.ellipse(x + w / 2 - 10, y - 4, 11, 6, -0.4, 0, Math.PI * 2); ctx.ellipse(x + w / 2 + 10, y - 4, 11, 6, 0.4, 0, Math.PI * 2); ctx.fill();
  }
}

function drawStar(ctx: CanvasRenderingContext2D, x: number, y: number, r: number, glow: number) {
  ctx.save(); ctx.translate(x, y);
  ctx.shadowColor = "rgba(255,215,90,0.9)"; ctx.shadowBlur = 12 + glow * 14;
  const g = ctx.createLinearGradient(0, -r, 0, r); g.addColorStop(0, "#fff3b0"); g.addColorStop(1, "#d4a72c");
  ctx.fillStyle = g; ctx.beginPath();
  for (let i = 0; i < 10; i++) { const a = -Math.PI / 2 + (i * Math.PI) / 5, rr = i % 2 ? r * 0.45 : r; ctx.lineTo(Math.cos(a) * rr, Math.sin(a) * rr); }
  ctx.closePath(); ctx.fill(); ctx.restore();
}

/** Fairy light positions: swags across each tier. */
const LIGHTS = (() => {
  const rand = seeded(77), out: { x: number; y: number; c: string; p: number }[] = [];
  const colors = ["#fff2c2", "#ffd166", "#ff8fa3", "#9be7ff", "#b9ff9c", "#fff2c2"];
  for (let i = 0; i < 5; i++) {
    const top = 95 + i * 92, bottom = 255 + i * 92, hw = 80 + i * 46;
    for (const f of [0.42, 0.9]) {
      const y = top + (bottom - top) * f, half = hw * Math.pow(f, 0.85) * 0.9, n = Math.round(6 + half / 14);
      for (let k = 0; k <= n; k++) { const tt = k / n, x = W / 2 - half + tt * half * 2; out.push({ x, y: y - 8 + Math.sin(tt * Math.PI) * 22, c: colors[Math.floor(rand() * colors.length)], p: rand() * 6.28 }); }
    }
  }
  return out;
})();

type Flake = { x: number; y: number; r: number; v: number; d: number };

// ---------------------------------------------------------------- component

export type DiscordPost = {
  channel: string | null; channelUrl: string | null;
  mine: { status: string; error: string | null; at: string; url: string | null } | null;
};

export function TreeDecorator({ year, guild, discord }: { year: number; guild: string; discord: DiscordPost }) {
  const router = useRouter();
  const [sending, setSending] = useState(false);
  const storeKey = `mgt-xmas-tree-${year}`;
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const sceneRef = useRef<HTMLCanvasElement | null>(null);
  const photosRef = useRef(new Map<string, HTMLImageElement>());
  const flakesRef = useRef<Flake[]>([]);
  const fileRef = useRef<HTMLInputElement>(null);
  const nameRef = useRef<HTMLInputElement>(null);

  const [name, setName] = useState("");
  const [note, setNote] = useState("");
  const [ornaments, setOrnaments] = useState<Ornament[]>([]);
  const [photoData, setPhotoData] = useState<Record<string, string>>({});
  const [picked, setPicked] = useState<Kind | null>(null);
  const [photoStyle, setPhotoStyle] = useState<"circle" | "cutout">("circle");
  const [selected, setSelected] = useState<number | null>(null);
  const [lights, setLights] = useState(true);
  const [snow, setSnow] = useState(true);
  const [tags, setTags] = useState(false);
  const [history, setHistory] = useState<Ornament[][]>([]);
  const [status, setStatus] = useState("");
  const [saved, setSaved] = useState<string | null>(null);
  const [loaded, setLoaded] = useState(false);
  const [opened, setOpened] = useState<number[]>([]);
  const adventKey = `mgt-advent-${year}`;

  // Mirror of the state for the animation loop and pointer handlers.
  const live = useRef({ ornaments, selected, lights, snow, tags });
  live.current = { ornaments, selected, lights, snow, tags };

  const loadPhoto = useCallback((id: string, url: string) => new Promise<void>((resolve) => {
    const img = new Image();
    img.onload = () => { photosRef.current.set(id, img); resolve(); };
    img.onerror = () => resolve();
    img.src = url;
  }), []);

  // Restore this device's tree.
  useEffect(() => {
    const restore = async () => {
      try {
        const s = JSON.parse(localStorage.getItem(storeKey) ?? "null") as Saved | null;
        if (s) {
          await Promise.all(Object.entries(s.photos ?? {}).map(([id, url]) => loadPhoto(id, url)));
          setPhotoData(s.photos ?? {}); setOrnaments(s.ornaments ?? []); setName(s.name ?? ""); setNote(s.note ?? "");
          setLights(s.lights ?? true); setSnow(s.snow ?? true); setTags(s.tags ?? false);
        }
        if (window.matchMedia("(prefers-reduced-motion: reduce)").matches && !s) setSnow(false);
        setOpened(JSON.parse(localStorage.getItem(adventKey) ?? "[]"));
      } catch { /* a broken save just starts a fresh tree */ }
      setLoaded(true);
    };
    void restore();
  }, [storeKey, adventKey, loadPhoto]);

  // Save it whenever it changes (photos that are no longer on the tree are dropped).
  useEffect(() => {
    if (!loaded) return;
    const used = new Set(ornaments.flatMap((o) => (o.kind.type === "photo" ? [o.kind.photoId] : [])));
    const photos = Object.fromEntries(Object.entries(photoData).filter(([id]) => used.has(id) || (picked?.type === "photo" && picked.photoId === id)));
    try {
      localStorage.setItem(storeKey, JSON.stringify({ ornaments, photos, name, note, lights, snow, tags } satisfies Saved));
    } catch {
      queueMicrotask(() => setStatus("This device is out of space to remember the tree. Save the picture before you leave the page."));
    }
  }, [loaded, ornaments, photoData, name, note, lights, snow, tags, picked, storeKey]);

  // Draw loop.
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = W * dpr; canvas.height = H * dpr;
    const ctx = canvas.getContext("2d")!;
    if (!sceneRef.current) {
      const off = document.createElement("canvas"); off.width = W * dpr; off.height = H * dpr;
      const octx = off.getContext("2d")!; octx.scale(dpr, dpr); drawScene(octx); sceneRef.current = off;
    }
    const rand = seeded(5);
    flakesRef.current = Array.from({ length: 70 }, () => ({ x: rand() * W, y: rand() * H, r: 1 + rand() * 2.6, v: 0.3 + rand() * 0.8, d: rand() * 6.28 }));
    const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    let raf = 0;
    const frame = (time: number) => {
      const t = still ? 0 : time / 1000;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      paint(ctx, t, { ...live.current, highlight: true });
      if (live.current.snow && !still) for (const f of flakesRef.current) { f.y += f.v; f.x += Math.sin(t + f.d) * 0.3; if (f.y > H + 4) { f.y = -4; f.x = Math.random() * W; } }
      raf = requestAnimationFrame(frame);
    };
    raf = requestAnimationFrame(frame);
    return () => cancelAnimationFrame(raf);
  }, []);

  function paint(ctx: CanvasRenderingContext2D, t: number, o: { ornaments: Ornament[]; selected: number | null; lights: boolean; snow: boolean; tags: boolean; highlight: boolean }) {
    if (sceneRef.current) ctx.drawImage(sceneRef.current, 0, 0, W, H);
    if (o.lights) {
      for (const l of LIGHTS) {
        const a = 0.55 + 0.45 * Math.sin(t * 2.2 + l.p);
        ctx.save(); ctx.globalAlpha = a; ctx.shadowColor = l.c; ctx.shadowBlur = 10; ctx.fillStyle = l.c;
        ctx.beginPath(); ctx.arc(l.x, l.y, 3.2, 0, Math.PI * 2); ctx.fill(); ctx.restore();
      }
    }
    drawStar(ctx, W / 2, 92, 34, o.lights ? 0.5 + 0.5 * Math.sin(t * 1.5) : 0.3);
    for (const orn of o.ornaments) drawOrnament(ctx, orn, photosRef.current);
    if (o.tags) for (const orn of o.ornaments) drawTag(ctx, orn);
    if (o.highlight && o.selected != null) {
      const s = o.ornaments.find((x) => x.id === o.selected);
      if (s) {
        ctx.save(); ctx.strokeStyle = "#ffd75e"; ctx.lineWidth = 2.5; ctx.setLineDash([6, 5]); ctx.lineDashOffset = -t * 20;
        ctx.beginPath(); ctx.arc(s.x, s.y - SIZES[s.size] * 0.15, SIZES[s.size] * 1.6, 0, Math.PI * 2); ctx.stroke(); ctx.restore();
      }
    }
    if (o.snow) {
      ctx.fillStyle = "rgba(255,255,255,0.85)";
      for (const f of flakesRef.current) { ctx.beginPath(); ctx.arc(f.x, f.y, f.r, 0, Math.PI * 2); ctx.fill(); }
    }
  }

  // ------------------------------------------------ editing

  const commit = (next: Ornament[]) => { setHistory((h) => [...h.slice(-49), ornaments]); setOrnaments(next); };
  const update = (id: number, patch: Partial<Ornament>) => commit(ornaments.map((o) => (o.id === id ? { ...o, ...patch } : o)));
  const sel = ornaments.find((o) => o.id === selected) ?? null;

  const toPoint = (e: React.PointerEvent) => {
    const r = canvasRef.current!.getBoundingClientRect();
    return { x: ((e.clientX - r.left) / r.width) * W, y: ((e.clientY - r.top) / r.height) * H };
  };
  const hit = (x: number, y: number) => {
    for (let i = ornaments.length - 1; i >= 0; i--) {
      const o = ornaments[i], r = SIZES[o.size] * 1.25;
      if ((o.x - x) ** 2 + (o.y - y) ** 2 <= r * r) return o;
    }
    return null;
  };
  const drag = useRef<{ id: number; dx: number; dy: number; before: Ornament[]; moved: boolean } | null>(null);

  const onDown = (e: React.PointerEvent<HTMLCanvasElement>) => {
    const p = toPoint(e), o = hit(p.x, p.y);
    if (o) {
      setSelected(o.id);
      drag.current = { id: o.id, dx: o.x - p.x, dy: o.y - p.y, before: ornaments, moved: false };
      e.currentTarget.setPointerCapture(e.pointerId);
      return;
    }
    if (!picked) { setSelected(null); setStatus("Pick an ornament above, then tap the tree to hang it."); return; }
    const by = name.trim();
    if (!by) { setStatus("Add your name first, so everyone knows who hung it."); nameRef.current?.focus(); return; }
    const id = Date.now();
    commit([...ornaments, { id, kind: picked, x: p.x, y: p.y, size: "M", rot: 0, by: by.slice(0, 24), note: note.trim().slice(0, 80) }]);
    setSelected(id);
    setStatus("Hung! Drag it to move it, or use the controls below the tree to resize and rotate.");
  };
  const onMove = (e: React.PointerEvent<HTMLCanvasElement>) => {
    const d = drag.current;
    if (!d) return;
    const p = toPoint(e), x = Math.max(0, Math.min(W, p.x + d.dx)), y = Math.max(0, Math.min(H, p.y + d.dy));
    d.moved = true;
    setOrnaments((list) => list.map((o) => (o.id === d.id ? { ...o, x, y } : o)));
  };
  const onUp = () => {
    const d = drag.current;
    if (d?.moved) setHistory((h) => [...h.slice(-49), d.before]);
    drag.current = null;
  };

  const undo = () => {
    if (!history.length) return;
    setOrnaments(history[history.length - 1]); setHistory((h) => h.slice(0, -1)); setSelected(null);
  };

  const addPhoto = async (file: File) => {
    const url = URL.createObjectURL(file);
    const img = new Image();
    await new Promise<void>((ok, bad) => { img.onload = () => ok(); img.onerror = () => bad(); img.src = url; }).catch(() => null);
    URL.revokeObjectURL(url);
    if (!img.width) { setStatus("That file isn't a picture this browser can open."); return; }
    // Shrink it so the tree fits in the device's storage.
    const scale = Math.min(1, 320 / Math.max(img.width, img.height));
    const c = document.createElement("canvas"); c.width = Math.round(img.width * scale); c.height = Math.round(img.height * scale);
    c.getContext("2d")!.drawImage(img, 0, 0, c.width, c.height);
    const data = c.toDataURL("image/png");
    const photoId = `p${Date.now()}`;
    await loadPhoto(photoId, data);
    setPhotoData((m) => ({ ...m, [photoId]: data }));
    setPicked({ type: "photo", photoId, style: photoStyle });
    setStatus("Photo ready. Tap the tree to hang it.");
  };

  /** The finished tree, without the selection ring, with the guild title and decorators underneath. */
  const renderExport = () => {
    const scale = 2, c = document.createElement("canvas");
    c.width = W * scale; c.height = (H + 70) * scale;
    const ctx = c.getContext("2d")!;
    ctx.scale(scale, scale);
    paint(ctx, 1.3, { ...live.current, highlight: false });
    ctx.fillStyle = "#1a1008"; ctx.fillRect(0, H, W, 70);
    ctx.fillStyle = "#e8c35a"; ctx.textAlign = "center"; ctx.font = "700 24px 'Cinzel Decorative', Georgia, serif";
    ctx.fillText(`${guild} Christmas ${year}`, W / 2, H + 32);
    const who = [...new Set(ornaments.map((o) => o.by))];
    ctx.fillStyle = "#b59b7a"; ctx.font = "15px Lora, Georgia, serif";
    ctx.fillText(who.length ? `Decorated by ${who.join(", ")}`.slice(0, 90) : "Decorated with love", W / 2, H + 56);
    return c;
  };

  const savePicture = () => {
    const url = renderExport().toDataURL("image/png");
    setSaved(url);
    const a = document.createElement("a");
    a.href = url; a.download = `${guild.toLowerCase()}-christmas-tree-${year}.png`; a.click();
    setStatus("Saved! If nothing downloaded, press and hold the picture below to save it.");
  };

  const postToDiscord = async () => {
    if (!ornaments.length) { setStatus("Hang at least one ornament before you post your tree."); return; }
    setSending(true);
    try {
      const blob = await new Promise<Blob | null>((ok) => renderExport().toBlob(ok, "image/jpeg", 0.9));
      if (!blob) throw new Error("This browser couldn't make the picture.");
      const form = new FormData();
      form.set("file", blob, "tree.jpg");
      form.set("decorators", [...new Set(ornaments.map((o) => o.by))].join("\n"));
      form.set("note", note);
      const res = await fetch("/api/christmas-tree", { method: "POST", body: form });
      const body = (await res.json().catch(() => ({}))) as { error?: string };
      if (!res.ok) throw new Error(body.error ?? "The website couldn't take the picture. Try again.");
      setStatus(`Sent! The bot will post it in #${discord.channel ?? "christmas-tree"} in a few seconds.`);
      router.refresh();
    } catch (e) {
      setStatus(e instanceof Error ? e.message : "Couldn't send the tree.");
    } finally {
      setSending(false);
    }
  };

  // While the bot hasn't posted it yet, check back every 5 seconds (for up to 2 minutes).
  const waiting = discord.mine?.status === "pending" || discord.mine?.status === "posting";
  useEffect(() => {
    if (!waiting) return;
    let n = 0;
    const id = setInterval(() => { if (++n > 24) clearInterval(id); router.refresh(); }, 5000);
    return () => clearInterval(id);
  }, [waiting, router]);

  const decorators = useMemo(() => {
    const m = new Map<string, number>();
    for (const o of ornaments) m.set(o.by, (m.get(o.by) ?? 0) + 1);
    return [...m.entries()];
  }, [ornaments]);

  const pickerItems: { key: string; kind: Kind; title: string }[] = [
    ...Object.keys(photoData).map((photoId) => ({ key: photoId, kind: { type: "photo", photoId, style: photoStyle } as Kind, title: "Your photo" })),
    ...[...opened.filter((d) => d >= 1 && d <= 25).sort((a, b) => b - a).map((d) => ADVENT[d - 1].ornament), ...STARTERS].map((k) => ({
      key: k.type === "bauble" ? k.id : k.char, kind: k as Kind, title: k.type === "bauble" ? label(k) : ADVENT.find((a) => a.ornament.type === "emoji" && a.ornament.char === k.char)?.name ?? k.char,
    })),
  ];
  const openDoor = (day: number) => {
    if (opened.includes(day)) return;
    const next = [...opened, day];
    setOpened(next);
    try { localStorage.setItem(adventKey, JSON.stringify(next)); } catch { /* ignore */ }
    setPicked(ADVENT[day - 1].ornament);
  };
  const same = (a: Kind | null, b: Kind) => !!a && a.type === b.type && (a.type === "bauble" ? a.id === (b as typeof a).id : a.type === "emoji" ? a.char === (b as typeof a).char : a.photoId === (b as { photoId: string }).photoId);

  return (
    <div className="mx-auto max-w-xl space-y-4">
      <AdventCalendar year={year} opened={opened} onOpen={openDoor} />
      <section className="xmas-card space-y-3">
        <div>
          <label className="xmas-label" htmlFor="xmas-name">1. Your name</label>
          <input id="xmas-name" ref={nameRef} className="xmas-field" value={name} maxLength={24} placeholder="e.g. Rosie" onChange={(e) => setName(e.target.value)} />
        </div>
        <div>
          <label className="xmas-label" htmlFor="xmas-note">Optional note for your ornaments</label>
          <input id="xmas-note" className="xmas-field" value={note} maxLength={80} placeholder="e.g. Merry Christmas!" onChange={(e) => setNote(e.target.value)} />
        </div>
      </section>

      <div className="space-y-3">
      <section className="xmas-card sticky top-[3.6rem] z-[5] space-y-1.5 !py-2.5 shadow-lg shadow-black/40">
        <div className="flex items-center justify-between gap-2">
          <p className={`text-sm leading-tight ${picked ? "font-semibold text-sky-700" : "text-stone-600"}`}>
            {picked ? `${pickedName(picked)} selected: tap the tree to hang it!` : "2. Pick an ornament, then tap the tree."}
          </p>
          {picked && <button type="button" className="xmas-btn shrink-0 !py-1" onClick={() => setPicked(null)}>Done</button>}
        </div>
        <div className="-mx-1 flex gap-1.5 overflow-x-auto px-1 pb-1">
          <button type="button" onClick={() => fileRef.current?.click()} className="flex h-12 w-12 shrink-0 items-center justify-center rounded-xl border-2 border-dashed border-stone-400 text-[10px] font-semibold leading-tight text-stone-700"><span>📷<br />Photo</span></button>
          <input ref={fileRef} type="file" accept="image/*" className="hidden" onChange={(e) => { const f = e.target.files?.[0]; if (f) void addPhoto(f); e.target.value = ""; }} />
          {pickerItems.map((it) => (
            <button key={it.key} type="button" title={it.title} aria-label={it.title} onClick={() => setPicked(same(picked, it.kind) ? null : it.kind)}
              className={`flex h-12 w-12 shrink-0 items-center justify-center rounded-xl border-2 ${same(picked, it.kind) ? "border-amber-400 bg-amber-50" : "border-stone-200 bg-stone-100"}`}>
              <Thumb kind={it.kind} photos={photosRef.current} />
            </button>
          ))}
        </div>
        {(picked?.type === "photo" || Object.keys(photoData).length > 0) && <fieldset className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-stone-600">
          <legend className="sr-only">Photo style</legend>
          <span>Photo style:</span>
          {(["circle", "cutout"] as const).map((s) => (
            <label key={s} className="flex items-center gap-1.5">
              <input type="radio" name="photo-style" checked={photoStyle === s} onChange={() => { setPhotoStyle(s); if (picked?.type === "photo") setPicked({ ...picked, style: s }); }} />
              {s === "circle" ? "Circular ornament" : "Original cutout"}
            </label>
          ))}
        </fieldset>}
      </section>

      <div className="overflow-hidden rounded-2xl border-2 border-gold/70 shadow-xl shadow-black/50">
        <canvas ref={canvasRef} className="block aspect-[3/4] w-full cursor-pointer touch-none select-none"
          onPointerDown={onDown} onPointerMove={onMove} onPointerUp={onUp} onPointerCancel={onUp}
          aria-label="The Christmas tree. Tap to hang the ornament you picked, drag an ornament to move it." role="img" />
      </div>
      </div>
      {status && <p className="rounded-lg bg-black/30 px-3 py-2 text-center text-sm text-parchment" aria-live="polite">{status}</p>}

      {sel && (
        <section className="xmas-card space-y-3">
          <div>
            <h3 className="font-semibold text-stone-800">Placed by {sel.by}</h3>
            {sel.note && <p className="text-sm italic text-stone-600">“{sel.note}”</p>}
            <p className="text-sm text-stone-500">Drag the ornament on the tree to move it.</p>
          </div>
          <div className="flex flex-wrap gap-2">
            {(Object.keys(SIZES) as Size[]).map((s) => (
              <button key={s} type="button" className={`xmas-btn w-11 ${sel.size === s ? "!bg-sky-600 !text-white" : ""}`} onClick={() => update(sel.id, { size: s })} aria-label={`Size ${s}`}>{s}</button>
            ))}
            <button type="button" className="xmas-btn" onClick={() => update(sel.id, { rot: sel.rot - 15 })}>↺ −15°</button>
            <button type="button" className="xmas-btn" onClick={() => update(sel.id, { rot: sel.rot + 15 })}>↻ +15°</button>
          </div>
          <div className="flex flex-wrap gap-2">
            <button type="button" className="xmas-btn" onClick={() => commit([...ornaments.filter((o) => o.id !== sel.id), sel])}>Bring to front</button>
            <button type="button" className="xmas-btn !text-red-700" onClick={() => { commit(ornaments.filter((o) => o.id !== sel.id)); setSelected(null); }}>Remove</button>
            <button type="button" className="xmas-btn" onClick={() => setSelected(null)}>Done</button>
          </div>
        </section>
      )}

      <section className="xmas-card space-y-3">
        <h3 className="font-semibold text-stone-800">Tree options</h3>
        <div className="flex flex-wrap gap-2">
          <button type="button" className={`xmas-btn ${lights ? "!bg-sky-600 !text-white" : ""}`} onClick={() => setLights(!lights)}>✨ Fairy lights: {lights ? "On" : "Off"}</button>
          <button type="button" className={`xmas-btn ${snow ? "!bg-sky-600 !text-white" : ""}`} onClick={() => setSnow(!snow)}>❄️ Falling snow: {snow ? "On" : "Off"}</button>
          <button type="button" className={`xmas-btn ${tags ? "!bg-sky-600 !text-white" : ""}`} onClick={() => setTags(!tags)}>{tags ? "Hide" : "Show"} name tags</button>
          <button type="button" className="xmas-btn" onClick={undo} disabled={!history.length}>↶ Undo</button>
          {ornaments.length > 0 && (
            <button type="button" className="xmas-btn !text-red-700" onClick={() => { if (confirm("Take every ornament off the tree?")) { commit([]); setSelected(null); } }}>Clear tree</button>
          )}
        </div>
      </section>

      <section className="xmas-card space-y-2">
        <h3 className="font-semibold text-stone-800">Decorators ({decorators.length} {decorators.length === 1 ? "person" : "people"}, {ornaments.length} ornament{ornaments.length === 1 ? "" : "s"})</h3>
        {decorators.length === 0 ? <p className="text-sm text-stone-500">Nobody yet. Be the first to hang one!</p> : (
          <div className="flex flex-wrap gap-2">
            {decorators.map(([who, n]) => (
              <span key={who} className="flex items-center gap-2 rounded-full bg-stone-100 px-3 py-1 text-sm text-stone-800">
                <span className="h-2.5 w-2.5 rounded-full" style={{ background: dotFor(who) }} />{who} <span className="text-stone-500">{n}</span>
              </span>
            ))}
          </div>
        )}
      </section>

      <section className="xmas-card space-y-3">
        <h3 className="font-semibold text-stone-800">Save your tree picture</h3>
        <p className="text-sm text-stone-600">When your tree is decorated, post it in Discord so everyone can vote for the official {year} {guild} Christmas Tree. Changed it since? Post again and your Discord post updates.</p>
        <div className="flex flex-wrap gap-2">
          {discord.channel && (
            <button type="button" disabled={sending || waiting} className="rounded-lg bg-[#5865f2] px-4 py-2.5 font-semibold text-white hover:brightness-110 disabled:opacity-60" onClick={() => void postToDiscord()}>
              {sending ? "Sending…" : discord.mine ? `Update my tree in #${discord.channel}` : `Post my tree in #${discord.channel}`}
            </button>
          )}
          <button type="button" className="rounded-lg bg-sky-600 px-4 py-2.5 font-semibold text-white hover:bg-sky-500" onClick={savePicture}>Save tree picture (.png)</button>
        </div>
        {discord.mine && (
          <p className="text-sm text-stone-600">
            {waiting && "⏳ Waiting for the bot to post your tree…"}
            {discord.mine.status === "posted" && <>✅ Your tree is in {discord.mine.url ? <a href={discord.mine.url} target="_blank" rel="noreferrer" className="font-semibold text-[#5865f2] underline">#{discord.channel ?? "christmas-tree"}</a> : `#${discord.channel ?? "christmas-tree"}`}. Posting again updates that same post.</>}
            {discord.mine.status === "failed" && `⚠️ The bot couldn't post it: ${discord.mine.error ?? "unknown error"}. Try again, or tell an admin.`}
          </p>
        )}
        {!discord.channel && <p className="text-xs text-stone-500">Posting straight to Discord turns on once an admin picks the tree channel with <code>/christmas_channel</code>.</p>}
        {saved && <img src={saved} alt="Your decorated tree" className="mx-auto w-full max-w-xs rounded-lg border border-stone-300" />}
      </section>

      <section className="xmas-card">
        <h3 className="mb-2 font-semibold text-stone-800">How to decorate</h3>
        <ol className="list-decimal space-y-1.5 pl-5 text-sm text-stone-700">
          <li>Enter your name, tap an ornament in the bar above the tree, then tap the tree to hang it.</li>
          <li>Drag any ornament to move it; tap it to resize, rotate, or remove it.</li>
          <li>Add your own picture with <b>+ Photo</b>, as a round ornament or as a cutout.</li>
          <li>When you&apos;re done, tap <b>Post my tree</b> and the bot puts it in the tree channel for everyone to vote on. Post again any time to update it.</li>
          <li>Want a copy? <b>Save tree picture (.png)</b>. On iPhone or iPad, press and hold the picture that appears to save it to Photos.</li>
        </ol>
        <p className="mt-2 text-xs text-stone-500">Your tree is kept on this device until you clear it. Friends can add ornaments too: pass them your phone and they type their own name.</p>
      </section>
    </div>
  );
}

/** A small preview of an ornament for the picker bar. */
function Thumb({ kind, photos }: { kind: Kind; photos: Map<string, HTMLImageElement> }) {
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const c = ref.current;
    if (!c) return;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    c.width = 40 * dpr; c.height = 40 * dpr;
    const ctx = c.getContext("2d")!;
    ctx.scale(dpr, dpr); ctx.clearRect(0, 0, 40, 40);
    drawOrnament(ctx, { id: 0, kind, x: 20, y: 23, size: "S", rot: 0, by: "", note: "" }, photos);
  }, [kind, photos]);
  return <canvas ref={ref} className="h-10 w-10" aria-hidden />;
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

/** 25 doors, one a day in December, each with a new ornament for the tree. Past doors can still be opened. */
function AdventCalendar({ year, opened, onOpen }: { year: number; opened: number[]; onOpen: (day: number) => void }) {
  const now = useNow(60_000);
  const [shown, setShown] = useState<number | null>(null);
  const unlocked = (day: number) => now != null && now >= new Date(year, 11, day).getTime();
  const msg = shown ? ADVENT[shown - 1] : null;
  const daysLeft = shown && now != null ? Math.ceil((new Date(year, 11, shown).getTime() - now) / 86_400_000) : 0;
  const ready = ADVENT.filter((_, i) => unlocked(i + 1) && !opened.includes(i + 1)).length;
  return (
    <section className="space-y-3">
      <div className="flex items-baseline justify-between gap-2">
        <h2 className="h2">🎁 Advent calendar</h2>
        <span className="text-xs text-muted">{ready ? `${ready} door${ready === 1 ? "" : "s"} waiting` : `${opened.length}/25 ornaments`}</span>
      </div>
      <div className="grid grid-cols-5 gap-2">
        {ADVENT.map((a, i) => {
          const day = i + 1, can = unlocked(day), isOpen = can && opened.includes(day);
          const k = a.ornament;
          return (
            <button key={day} type="button" onClick={() => { setShown(day); if (can) onOpen(day); }}
              aria-label={`December ${day}${can ? (isOpen ? `, ${a.name}` : "") : ", locked"}`}
              className={`relative aspect-square rounded-lg border text-center transition ${
                isOpen ? "border-gold/60 bg-gold/15" : can ? "advent-ready border-accent/70 bg-red-900/50 hover:bg-red-800/60" : "border-line bg-black/30 opacity-60"
              } ${shown === day ? "ring-2 ring-gold" : ""}`}>
              <span className="absolute left-1.5 top-1 text-[10px] text-muted sm:text-xs">{day}</span>
              <span className="flex h-full items-center justify-center text-2xl sm:text-3xl">
                {isOpen ? (k.type === "emoji" ? k.char : <span className="inline-block h-7 w-7 rounded-full sm:h-8 sm:w-8" style={{ background: `radial-gradient(circle at 35% 30%, ${BAUBLES.find((b) => b.id === k.id)?.light}, ${BAUBLES.find((b) => b.id === k.id)?.base} 50%, ${BAUBLES.find((b) => b.id === k.id)?.dark})` }} />) : can ? "🎁" : "🔒"}
              </span>
            </button>
          );
        })}
      </div>
      <div className="panel min-h-[5rem] text-center" aria-live="polite">
        {!msg && <p className="text-sm text-muted">{ready ? "Tap a 🎁 door to open it and get a new ornament." : "Come back tomorrow for the next door!"}</p>}
        {msg && unlocked(shown!) && (
          <>
            <p className="h2">{msg.title}</p>
            <p className="text-sm text-parchment/90">{msg.text}</p>
            <p className="mt-1 text-sm font-semibold text-gold">New ornament: {msg.name}. It&apos;s ready in the ornament bar below.</p>
          </>
        )}
        {msg && !unlocked(shown!) && <p className="text-sm text-muted">🔒 No peeking! Door {shown} opens in {daysLeft} day{daysLeft === 1 ? "" : "s"}.</p>}
      </div>
    </section>
  );
}
