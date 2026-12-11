"""
Recognises a flower from its picture, without any AI service: each picture becomes a small colour and
shape signature (background removed), compared against a library of named pictures.

The library (bot/data/art_refs.npz + art_refs.json) fills itself from:
  - G-Comp cards that members confirm or correct (/gcomp_scan), the best source, same artwork;
  - gallery cards read by /flower_update_myflowers (the name is on the card);
  - wiki pictures (/gcomp_learn_wiki downloads them for every flower on the website).

Suggestions are ranked; the scan only auto-fills a card when the best match is clearly ahead.
"""
import json
import os
import threading
from typing import Optional

import numpy as np
from PIL import Image

LIB_DIR = "data"
NPZ = os.path.join(LIB_DIR, "art_refs.npz")
META = os.path.join(LIB_DIR, "art_refs.json")
SIZE = 96


def _rgb_to_lab(a: np.ndarray) -> np.ndarray:
    """sRGB (0-255) to CIE Lab, vectorised."""
    c = a / 255.0
    c = np.where(c > 0.04045, ((c + 0.055) / 1.055) ** 2.4, c / 12.92)
    xyz = c @ np.array([[0.4124, 0.2126, 0.0193], [0.3576, 0.7152, 0.1192], [0.1805, 0.0722, 0.9505]])
    xyz /= np.array([0.95047, 1.0, 1.08883])
    f = np.where(xyz > 0.008856, np.cbrt(xyz), 7.787 * xyz + 16 / 116)
    return np.stack([116 * f[..., 1] - 16, 500 * (f[..., 0] - f[..., 1]), 200 * (f[..., 1] - f[..., 2])], axis=-1)


def foreground(img: Image.Image) -> tuple[np.ndarray, np.ndarray]:
    """(Lab pixels, mask) at SIZE x SIZE. The background is whatever colour fills the picture's edges
    (card colour, halo, or transparency for wiki PNGs)."""
    if img.mode in ("RGBA", "LA", "P"):
        rgba = img.convert("RGBA")
        bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        alpha = np.asarray(rgba.resize((SIZE, SIZE)).getchannel("A")) > 40
        img = Image.alpha_composite(bg, rgba).convert("RGB")
    else:
        alpha = None
    small = img.convert("RGB").resize((SIZE, SIZE), Image.BILINEAR)
    lab = _rgb_to_lab(np.asarray(small).astype(float))
    if alpha is not None:
        return lab, alpha
    border = np.concatenate([lab[:4].reshape(-1, 3), lab[-4:].reshape(-1, 3), lab[:, :4].reshape(-1, 3), lab[:, -4:].reshape(-1, 3)])
    # The background can be a gradient: compare each pixel with the nearest of several border colours.
    picks = border[np.linspace(0, len(border) - 1, 24).astype(int)]
    d = np.min(np.linalg.norm(lab[:, :, None, :] - picks[None, None], axis=-1), axis=-1)
    mask = d > 14
    return lab, mask


def signature(img: Image.Image) -> np.ndarray:
    """A fixed-length vector, built to survive different drawings of the same flower:
    the petal colours (leaves and stems left out), how much greenery there is, and where colours sit."""
    lab, mask = foreground(img)
    if mask.sum() < 30:
        mask = np.ones(mask.shape, bool)
    L, A, B = lab[..., 0], lab[..., 1], lab[..., 2]
    chroma = np.hypot(A, B)
    hue = (np.degrees(np.arctan2(B, A)) + 360) % 360
    green = mask & (hue > 95) & (hue < 200) & (chroma > 12)
    petals = mask & ~green
    if petals.sum() < 20:
        petals = mask
    # Petal hue (colourful pixels) and lightness (pale/white petals) histograms.
    colourful = petals & (chroma > 15)
    h_hue, _ = np.histogram(hue[colourful], bins=24, range=[0, 360], weights=np.minimum(chroma[colourful], 60))
    h_l, _ = np.histogram(L[petals], bins=8, range=[0, 100])
    h_c, _ = np.histogram(chroma[petals], bins=6, range=[0, 90])
    norm = lambda h: np.sqrt(h / max(h.sum(), 1e-9))
    pale = np.array([(petals & (chroma < 15)).sum() / max(petals.sum(), 1)])
    greenery = np.array([green.sum() / max(mask.sum(), 1)])
    # Where the petal colour sits: mean a*, b* of petals in a 3x3 grid over the flower's bounding box.
    ys, xs = np.where(mask)
    y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
    grid = []
    for gy in range(3):
        for gx in range(3):
            sy = slice(y0 + (y1 - y0) * gy // 3, y0 + (y1 - y0) * (gy + 1) // 3 + 1)
            sx = slice(x0 + (x1 - x0) * gx // 3, x0 + (x1 - x0) * (gx + 1) // 3 + 1)
            m = petals[sy, sx]
            grid.extend((lab[sy, sx][m].mean(axis=0)[1:] / 100) if m.any() else [0.0, 0.0])
    return np.concatenate([norm(h_hue) * 1.3, norm(h_l) * 0.8, norm(h_c) * 0.6, pale, greenery, np.array(grid) * 0.5])


class ArtLibrary:
    def __init__(self):
        self.lock = threading.Lock()
        self.vecs = np.zeros((0, 0))
        self.labels: list[dict] = []   # [{"name", "flowerId", "source"}]
        self.load()

    def load(self):
        if os.path.exists(NPZ) and os.path.exists(META):
            self.vecs = np.load(NPZ)["v"]
            with open(META, encoding="utf-8") as f:
                self.labels = json.load(f)
        if len(self.labels) != len(self.vecs):
            self.vecs, self.labels = np.zeros((0, 0)), []

    def save(self):
        os.makedirs(LIB_DIR, exist_ok=True)
        np.savez_compressed(NPZ, v=self.vecs)
        with open(META + ".tmp", "w", encoding="utf-8") as f:
            json.dump(self.labels, f)
        os.replace(META + ".tmp", META)

    def add(self, img: Image.Image, name: str, flower_id: Optional[int], source: str, save: bool = True):
        v = signature(img)
        with self.lock:
            self.vecs = v[None] if not len(self.vecs) else np.vstack([self.vecs, v])
            self.labels.append({"name": name, "flowerId": flower_id, "source": source})
            if save:
                self.save()

    def suggest(self, img: Image.Image, allowed: Optional[set] = None, k: int = 5) -> list[tuple[str, Optional[int], float]]:
        """Best matches as (name, flowerId, distance), one per name; `allowed` limits to these names."""
        if not len(self.vecs):
            return []
        v = signature(img)
        d = np.linalg.norm(self.vecs - v, axis=1)
        best: dict[str, tuple] = {}
        for i in np.argsort(d):
            lab = self.labels[i]
            if allowed is not None and lab["name"] not in allowed:
                continue
            if lab["name"] not in best:
                best[lab["name"]] = (lab["name"], lab.get("flowerId"), float(d[i]))
            if len(best) >= k:
                break
        return list(best.values())


def confident(sugs: list[tuple]) -> bool:
    """Auto-fill only when the best match is close and clearly ahead of the next name.
    Measured on real Quest-tab screenshots: the same card drawn again lands 0.07-0.46 away;
    any other flower was 0.54 or more."""
    if not sugs or sugs[0][2] >= 0.5:
        return False
    return len(sugs) == 1 or sugs[1][2] - sugs[0][2] > 0.1
