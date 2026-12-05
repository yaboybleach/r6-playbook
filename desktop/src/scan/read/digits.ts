/**
 * HUD digits read by matching templates of the game's own font, no OCR (a port of
 * r6playbook/digits.py): each digit is cut out, normalised to a 12 x 20 cell and compared with a
 * stored template per digit.
 */
import * as path from "path";
import { gameFile } from "../../core/gameData";
import { Img, components as cc, gray, img, median, resize } from "./cv";
import { ncc32 } from "./np32";
import { loadNpz } from "./npy";

export const templateDir = () => path.join(path.dirname(gameFile("x")), "..", "templates");
export const CELL_W = 12, CELL_H = 20, CELL_ASPECT = 0.62, WHITE = 225, MIN_SCORE = 0.6, MIN_MARGIN = 0.03;

export class Glyph {
  constructor(public x0: number, public y0: number, public x1: number, public y1: number) {}
  get h() {
    return this.y1 - this.y0;
  }
  get w() {
    return this.x1 - this.x0;
  }
  get cx() {
    return (this.x0 + this.x1) / 2;
  }
}
const pyRound = (x: number) => {
  const f = Math.floor(x), d = x - f;
  return d > 0.5 ? f + 1 : d < 0.5 ? f : f % 2 === 0 ? f : f + 1;
};

/** (gray > thresh) as a 0/1 mask. */
export function whiteMask(a: Img, thresh = WHITE): Img {
  const g = gray(a), out = img(g.w, g.h, 1);
  for (let i = 0; i < g.data.length; i++) out.data[i] = g.data[i] > thresh ? 1 : 0;
  return out;
}

export function components(mask: Img): Glyph[] {
  const [n, st] = cc(mask);
  const out: Glyph[] = [];
  for (let i = 1; i < n; i++) {
    const [x, y, w, h, area] = st[i];
    if (area >= 2) out.push(new Glyph(x, y, x + w, y + h));
  }
  return out.sort((a, b) => a.x0 - b.x0);
}

/** A fixed-width cell around the glyph (a narrow '1' stays narrow), resized to CELL_W x CELL_H. */
export function cell(mask: Img, g: Glyph, stretch = 1.0): Img {
  const cw = Math.max(g.w, Math.trunc(pyRound(g.h * CELL_ASPECT * stretch)));
  const x0 = Math.trunc(pyRound(g.cx - cw / 2));
  const pad = img(cw, g.h, 1, new Float32Array(cw * g.h));
  const sx0 = Math.max(0, x0), sx1 = Math.min(mask.w, x0 + cw), off = Math.max(0, -x0);
  for (let y = 0; y < g.h; y++) for (let x = sx0; x < sx1; x++) pad.data[y * cw + off + (x - sx0)] = mask.data[(g.y0 + y) * mask.w + x];
  return resize(pad, CELL_W, CELL_H, "area");
}

/** Normalised cross-correlation (NumPy's float32 arithmetic). */
export const ncc = (a: Float32Array, b: Float32Array) => ncc32(a, b);

const cache = new Map<string, Map<number, Float32Array>>();
/** The digit templates of a font (templates/<font>.npz), {} when there are none. */
export function loadTemplates(font: string): Map<number, Float32Array> {
  if (!cache.has(font)) {
    const m = new Map<number, Float32Array>();
    try {
      for (const [k, a] of loadNpz(path.join(templateDir(), `${font}.npz`))) m.set(Number(k), Float32Array.from(a.data as ArrayLike<number>));
    } catch {
      /* no templates */
    }
    cache.set(font, m);
  }
  return cache.get(font)!;
}

/** The cell shifted left/right by up to n pixels (zero-filled), to absorb rounding when it's cut. */
function shifts(c: Img, n = 1): Float32Array[] {
  const out = [c.data as Float32Array];
  for (let dx = 1; dx <= n; dx++) {
    const left = new Float32Array(c.data.length), right = new Float32Array(c.data.length);
    for (let y = 0; y < c.h; y++)
      for (let x = 0; x < c.w; x++) {
        if (x < c.w - dx) left[y * c.w + x] = c.data[y * c.w + x + dx];
        if (x >= dx) right[y * c.w + x] = c.data[y * c.w + x - dx];
      }
    out.push(left, right);
  }
  return out;
}

/** [best digit, its score, the margin over the runner-up]. */
export function classify(c: Img, templates: Map<number, Float32Array>): [number | null, number, number] {
  if (!templates.size) return [null, 0.0, 0.0];
  const variants = shifts(c);
  const scores = [...templates].map(([d, t]) => [Math.max(...variants.map((v) => ncc(v, t))), d] as [number, number]).sort((a, b) => b[0] - a[0] || b[1] - a[1]);
  const best = scores[0], second = scores.length > 1 ? scores[1] : [0.0, null];
  return [best[1], best[0], best[0] - (second[0] as number)];
}

// ---- clock ---------------------------------------------------------------------------------

/** The M:SS glyphs in a clock crop: [mask, [minute, tens, units]] or null. */
export function splitClock(a: Img, stretch = 1.0): [Img, Glyph[]] | null {
  const mask = whiteMask(a), comps = components(mask);
  if (!comps.length) return null;
  const hmax = Math.max(...comps.map((g) => g.h));
  if (hmax < 6) return null;
  const digits = comps.filter((g) => g.h >= 0.7 * hmax && g.w <= 1.2 * g.h * stretch);
  const dots = comps.filter((g) => g.h < 0.4 * hmax && g.w < 0.5 * hmax * stretch);
  if (digits.length !== 3) return null;
  const lo = digits[0].x1 - 1, hi = digits[1].x0 + 1;
  if (dots.filter((d) => lo <= d.cx && d.cx <= hi).length < 2) return null;
  return [mask, digits];
}

/** The clock in seconds, and the weakest digit score. */
export function readClockDigits(a: Img, stretch = 1.0): [number | null, number] {
  const templates = loadTemplates("clock"), found = splitClock(a, stretch);
  if (!found || !templates.size) return [null, 0.0];
  const [mask, digits] = found;
  const vals: number[] = [];
  let conf = 1.0;
  for (const g of digits) {
    const [d, score, margin] = classify(cell(mask, g, stretch), templates);
    if (d === null || score < MIN_SCORE || margin < MIN_MARGIN) return [null, score];
    vals.push(d);
    conf = Math.min(conf, score);
  }
  const [m, s10, s1] = vals;
  if (s10 > 5) return [null, conf];
  return [m * 60 + s10 * 10 + s1, conf];
}

// ---- numbers: gadget counters, health, ammo -------------------------------------------------

/** The digit strokes' mask for a polarity ('light', 'lighter' or 'auto'); null when there are none. */
export function counterMask(a: Img, polarity = "auto"): Img | null {
  const g = gray(a), w = g.w, h = g.h, d = g.data;
  const border: number[] = [];
  for (let x = 0; x < w; x++) border.push(d[x]);
  for (let x = 0; x < w; x++) border.push(d[(h - 1) * w + x]);
  for (let y = 0; y < h; y++) border.push(d[y * w]);
  for (let y = 0; y < h; y++) border.push(d[y * w + w - 1]);
  const bg = median(border);
  let lo = 255, top = 0;
  for (let i = 0; i < d.length; i++) {
    if (d[i] < lo) lo = d[i];
    if (d[i] > top) top = d[i];
  }
  const out = img(w, h, 1);
  const fill = (f: (v: number) => boolean) => {
    for (let i = 0; i < d.length; i++) out.data[i] = f(d[i]) ? 1 : 0;
    return out;
  };
  if (polarity === "auto") {
    const med = median(d);
    if (med - lo > top - med) {
      if (med - lo < 40) return null;
      return fill((v) => v < med - 0.5 * (med - lo));
    }
    polarity = "lighter";
  }
  if (polarity === "light") {
    if (top < WHITE) return null;
    const cut = Math.max(WHITE - 10, bg + 0.5 * (top - bg));
    return fill((v) => v > cut);
  }
  if (top - bg < 40) return null;
  return fill((v) => v > bg + 0.5 * (top - bg));
}

/** A blob too wide for one digit split at its thinnest columns. */
export function splitWide(mask: Img, g: Glyph, stretch: number): Glyph[] {
  if (g.w <= 1.2 * g.h * stretch) return [g];
  const maxW = 0.85 * g.h * stretch;
  const cols = new Array(g.w).fill(0);
  for (let y = g.y0; y < g.y1; y++) for (let x = g.x0; x < g.x1; x++) cols[x - g.x0] += mask.data[y * mask.w + x];
  const minW = Math.max(2, Math.trunc(0.3 * g.h * stretch));
  const cuts: number[] = [];
  let start = 0;
  while (g.w - start > maxW) {
    const lo = start + minW, hi = Math.min(g.w - minW, start + Math.trunc(pyRound(maxW)) + 1);
    if (hi <= lo) break;
    let c = lo;
    for (let k = lo; k < hi; k++) if (cols[k] < cols[c]) c = k;
    cuts.push(c);
    start = c;
  }
  const out: Glyph[] = [];
  let prev = 0;
  for (const c of [...cuts, g.w]) {
    let first = -1, last = -1;
    for (let y = g.y0; y < g.y1; y++) {
      let any = false;
      for (let x = g.x0 + prev; x < g.x0 + c; x++) if (mask.data[y * mask.w + x]) any = true;
      if (any) {
        if (first < 0) first = y - g.y0;
        last = y - g.y0;
      }
    }
    if (first >= 0) out.push(new Glyph(g.x0 + prev, g.y0 + first, g.x0 + c, g.y0 + last + 1));
    prev = c;
  }
  return out;
}

/** A HUD number from its crop (the tallest blobs, up to maxDigits adjacent ones). */
export function readNumber(a: Img, stretch = 1.0, maxDigits = 2, polarity = "auto"): [number | null, number] {
  const templates = loadTemplates("clock");
  if (a.w * a.h * a.c === 0 || !templates.size) return [null, 0.0];
  const mask = counterMask(a, polarity);
  if (!mask) return [null, 0.0];
  const comps = components(mask);
  if (!comps.length) return [null, 0.0];
  const hmax = Math.max(...comps.map((g) => g.h));
  if (hmax < 0.4 * a.h) return [null, 0.0];
  const tall = comps.filter((g) => g.h >= 0.8 * hmax).flatMap((g) => splitWide(mask, g, stretch));
  const digits = tall.filter((g) => g.h >= 0.8 * hmax && g.w <= 1.2 * g.h * stretch);
  if (!digits.length) return [null, 0.0];
  const run = digits.slice(0, 1);
  for (const g of digits.slice(1)) if (g.x0 - run[run.length - 1].x1 <= 0.4 * hmax && run.length < maxDigits) run.push(g);
  let val = 0, conf = 1.0;
  for (const g of run) {
    const [d, score, margin] = classify(cell(mask, g, stretch), templates);
    if (d === null || score < MIN_SCORE || margin < MIN_MARGIN) return [null, score];
    val = val * 10 + d;
    conf = Math.min(conf, score);
  }
  return [val, conf];
}

export const readCounterDigits = (a: Img, stretch = 1.0) => readNumber(a, stretch, 2, "lighter");
