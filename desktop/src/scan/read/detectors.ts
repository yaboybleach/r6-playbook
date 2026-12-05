/**
 * The image-only HUD readers (ports of r6playbook/detectors.py, lineup.read_icons and
 * roster_icons.read_team): clock and counters, health and ammo, the two rosters, drone view, the
 * drone destroyed X, Lion scans, the planted defuser, the VS banner, the lineup screen, and the
 * gadget and operator icons. Each takes a BGR frame (Img) and a Layout.
 */
import * as path from "path";
import { Img, cropBox, crop, cv, fromMat, gray, hsv, img, matchTemplate, maxOf, median, resize, withMats } from "./cv";
import { readClockDigits, readNumber, readCounterDigits, templateDir } from "./digits";
import { Layout } from "./layout";
import { ncc32 } from "./np32";
import { loadNpy, loadNpz } from "./npy";

/** Python's round() to an int: halves to even. */
export const pyRoundInt = (x: number) => {
  const f = Math.floor(x), d = x - f;
  return d > 0.5 ? f + 1 : d < 0.5 ? f : f % 2 === 0 ? f : f + 1;
};
const trunc = Math.trunc;
const roi = (frame: Img, layout: Layout, name: string) => cropBox(frame, layout.box(name, frame.w, frame.h));
const empty = (a: Img) => a.w * a.h * a.c === 0;

/** cv2.resize(a, None, fx=fx, fy=fy, interpolation): OpenCV works the scale from fx/fy itself. */
export function resizeBy(a: Img, fx: number, fy: number, interp: "area" | "linear" | "cubic"): Img {
  const c = cv();
  return withMats([a], (m) => {
    const o = new c.Mat();
    try {
      c.resize(m, o, new c.Size(0, 0), fx, fy, { area: c.INTER_AREA, linear: c.INTER_LINEAR, cubic: c.INTER_CUBIC }[interp]);
      return fromMat(o);
    } finally {
      o.delete();
    }
  });
}

// ---- numbers -----------------------------------------------------------------------------------

export const readClock = (frame: Img, layout: Layout) => readClockDigits(roi(frame, layout, "clock"), layout.stretch)[0];
export const readCounter = (frame: Img, layout: Layout, name: string) => readCounterDigits(roi(frame, layout, name), layout.stretch)[0];

/** Player health: white digits, or red ones for a moment after damage. */
export function readHealth(frame: Img, layout: Layout): number | null {
  const r = roi(frame, layout, "health");
  let v = readNumber(r, layout.stretch, 3, "light")[0];
  if (v === null && !empty(r)) {
    const n = r.w * r.h, red = new Uint8Array(n);
    let cnt = 0;
    for (let i = 0; i < n; i++) {
      const b = r.data[i * 3], g = r.data[i * 3 + 1], rr = r.data[i * 3 + 2];
      if (rr > 150 && rr - Math.max(g, b) > 70) {
        red[i] = 1;
        cnt++;
      }
    }
    if (cnt / n > 0.01) {
      const white = img(r.w, r.h, 3);
      for (let i = 0; i < n; i++) if (red[i]) white.data.fill(255, i * 3, i * 3 + 3);
      v = readNumber(white, layout.stretch, 3, "light")[0];
    }
  }
  return v;
}

/** The vertical extent of the weapon 1 and 2 rows, from their white key badges. */
export function weaponRows(frame: Img, layout: Layout): Map<number, [number, number]> {
  const { w, h } = frame;
  const [x0, y0, x1, y1] = layout.box("key_badges", w, h);
  const strip = crop(frame, Math.max(0, x0), Math.max(0, y0), x1, y1);
  const out = new Map<number, [number, number]>();
  if (empty(strip)) return out;
  const g = gray(strip), mask = img(g.w, g.h, 1);
  for (let i = 0; i < g.data.length; i++) mask.data[i] = g.data[i] > 200 ? 1 : 0;
  const c = cv();
  const [n, stats] = withMats([mask], (m) => {
    const lab = new c.Mat(), st = new c.Mat(), ce = new c.Mat();
    try {
      const k = c.connectedComponentsWithStats(m, lab, st, ce, 8, c.CV_32S);
      const s = st.data32S, rows: number[][] = [];
      for (let i = 0; i < k; i++) rows.push([s[i * 5], s[i * 5 + 1], s[i * 5 + 2], s[i * 5 + 3], s[i * 5 + 4]]);
      return [k, rows] as [number, number[][]];
    } finally {
      lab.delete();
      st.delete();
      ce.delete();
    }
  });
  const size = 0.028 * h * layout.scale;
  const badges = stats.slice(1, n).filter(([, , ww, hh]) => 0.6 * size <= hh && hh <= 1.6 * size && 0.6 * hh <= ww && ww <= 1.6 * hh * layout.stretch).map(([, y, , hh]) => [y, hh]).sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  if (badges.length >= 2)
    badges.slice(-2).forEach(([by, bh], i) => {
      const slot = i + 1, cy = y0 + by + bh / 2;
      const b = layout.box(`ammo_${slot}`, w, h);
      if (Math.abs(cy - (b[1] + b[3]) / 2) <= 0.03 * h) out.set(slot, [trunc(cy - 0.85 * bh), trunc(cy + 0.85 * bh)]);
    });
  return out;
}

/** Magazine count of weapon slot 1 or 2 (a light or dark bar, both handled). */
export function readAmmo(frame: Img, layout: Layout, slot: number, rows = weaponRows(frame, layout)): number | null {
  let [x0, y0, x1, y1] = layout.box(`ammo_${slot}`, frame.w, frame.h);
  if (rows.has(slot)) [y0, y1] = rows.get(slot)!;
  return readNumber(cropBox(frame, [x0, y0, x1, y1]), layout.stretch, 3, "auto")[0];
}

// ---- image-only flags ---------------------------------------------------------------------------

export const PLANT_RED = 0.55;
/** The defuser is planted: the clock box turns solid red. */
export function isPlanted(frame: Img, layout: Layout): boolean {
  const r = roi(frame, layout, "clock");
  if (empty(r)) return false;
  const v = hsv(r);
  let cnt = 0;
  const n = v.w * v.h;
  for (let i = 0; i < n; i++) {
    const hh = v.data[i * 3], s = v.data[i * 3 + 1], vv = v.data[i * 3 + 2];
    if ((hh < 8 || hh > 172) && s > 70 && vv > 90) cnt++;
  }
  return cnt / n > PLANT_RED;
}

/** Drone/camera view: the selector bar's Q and E keycaps with dark bar between them. */
export function isDroneView(frame: Img, layout: Layout): boolean {
  const r = roi(frame, layout, "drone_keys");
  if (empty(r)) return false;
  const g = gray(r);
  if (g.w < 20) return false;
  const col = new Float64Array(g.w);
  for (let x = 0; x < g.w; x++) {
    let k = 0;
    for (let y = 0; y < g.h; y++) if (g.data[y * g.w + x] > 200) k++;
    col[x] = k / g.h;
  }
  const n = col.length;
  const part = (a: number, b: number) => col.subarray(trunc(a * n), Math.max(trunc(a * n) + 1, trunc(b * n)));
  const mx = (p: Float64Array) => Math.max(...p), mn = (p: Float64Array) => p.reduce((s, v) => s + v, 0) / p.length;
  const keys = Math.min(mx(part(0.05, 0.16)), mx(part(0.85, 0.96)));
  const gaps = Math.max(mn(part(0.2, 0.33)), mn(part(0.7, 0.82)));
  return keys > 0.4 && gaps < 0.1;
}

/** The share of strong-red pixels where the watched drone's ring shows the destroyed X. */
export function droneLostScore(frame: Img, layout: Layout): number {
  const r = roi(frame, layout, "drone_keys");
  if (empty(r)) return 0.0;
  const n = r.w, c0 = trunc(0.35 * n), c1 = trunc(0.75 * n), mw = Math.max(0, c1 - c0);
  if (!mw) return 0.0;
  const red = new Uint8Array(mw * r.h), under = new Uint8Array(mw * r.h);
  let cnt = 0, ymin = Infinity, ymax = -1, xmin = Infinity, xmax = -1;
  for (let y = 0; y < r.h; y++)
    for (let x = 0; x < mw; x++) {
      const i = (y * n + c0 + x) * 3, b = r.data[i], g = r.data[i + 1], rr = r.data[i + 2];
      if (rr > 150 && g < 90 && b < 90 && rr - g > 90) {
        red[y * mw + x] = 1;
        cnt++;
        ymin = Math.min(ymin, y);
        ymax = Math.max(ymax, y);
        xmin = Math.min(xmin, x);
        xmax = Math.max(xmax, x);
      }
      if (rr > 150 && g > 150 && b < 100) under[y * mw + x] = 1;
    }
  if (!cnt) return 0.0;
  let u = 0;
  for (let y = ymin; y <= ymax; y++) for (let x = xmin; x <= xmax; x++) u += under[y * mw + x];
  return u >= 6 ? cnt / (mw * r.h) : 0.0;
}
export const DRONE_LOST_THRESHOLD = 0.01;
export const isDroneLost = (frame: Img, layout: Layout) => isDroneView(frame, layout) && droneLostScore(frame, layout) > DRONE_LOST_THRESHOLD;

let lionTpl: Img | null | undefined;
/** The Lion scan icon (templates/lion_scan.png, grey), set by loadReaderAssets. */
export const setLionTemplate = (t: Img | null) => (lionTpl = t);
export const LION_TPL_STRETCH = 1.185185, LION_TPL_HEIGHT = 720, LION_SCAN_THRESHOLD = 0.85;

/** How well the Lion scan icon matches under the round header. */
export function lionScanScore(frame: Img, layout: Layout): number {
  const r = roi(frame, layout, "lion_scan");
  if (!lionTpl || empty(r)) return 0.0;
  const fy = (frame.h / LION_TPL_HEIGHT) * layout.scale, fx = (fy * layout.stretch) / LION_TPL_STRETCH;
  const t = resizeBy(lionTpl, fx, fy, fy < 1 ? "area" : "linear");
  const g = gray(r);
  if (g.h < t.h || g.w < t.w) return 0.0;
  return maxOf(matchTemplate(g, t));
}
export const isLionScan = (frame: Img, layout: Layout) => lionScanScore(frame, layout) > LION_SCAN_THRESHOLD;

// ---- the rosters --------------------------------------------------------------------------------

export const DEAD_MIN_HEIGHT = 0.4, DEAD_THRESHOLD = 0.06, UNKNOWN_THRESHOLD = 0.62, LEFT_THRESHOLD = 0.9;

/** Per-row medians of the HSV value channel, and the S and V channels as arrays. */
function hsvRows(a: Img): { s: Uint8Array; v: Uint8Array; bg: Float64Array; w: number; h: number } {
  const x = hsv(a), n = x.w * x.h, s = new Uint8Array(n), v = new Uint8Array(n);
  for (let i = 0; i < n; i++) {
    s[i] = x.data[i * 3 + 1];
    v[i] = x.data[i * 3 + 2];
  }
  const bg = new Float64Array(x.h);
  for (let y = 0; y < x.h; y++) bg[y] = median(v.subarray(y * x.w, (y + 1) * x.w));
  return { s, v, bg, w: x.w, h: x.h };
}

/** How strongly a roster slot shows the dead-operator X. */
export function slotDeadScore(slot: Img): number {
  const strip = crop(slot, 0, trunc(slot.h * 0.72), slot.w, slot.h);
  if (empty(strip)) return 0.0;
  const { s, v, bg, w, h } = hsvRows(strip);
  const c0 = trunc(w * 0.25), c1 = trunc(w * 0.75), mw = c1 - c0;
  if (mw <= 0) return 0.0;
  let cnt = 0, first = -1, last = -1;
  for (let y = 0; y < h; y++)
    for (let x = c0; x < c1; x++) {
      const i = y * w + x;
      if (s[i] > 60 && v[i] > bg[y] + 50 && v[i] > 120) {
        cnt++;
        if (first < 0) first = y;
        last = y;
      }
    }
  if (first < 0 || (last - first + 1) / h < DEAD_MIN_HEIGHT) return 0.0;
  return cnt / (mw * h);
}

let leftTpl: Img | null = null;
export const setLeftTemplate = (t: Img | null) => (leftTpl = t);
/** How well the slot shows the disconnected-player plug. */
export function leftScore(slot: Img): number {
  if (!leftTpl || empty(slot)) return 0.0;
  const up = gray(crop(slot, 0, 0, slot.w, trunc(slot.h * 0.75)));
  const f = img(up.w, up.h, 1, Float32Array.from(up.data));
  return maxOf(matchTemplate(resize(f, 30, 45, "area"), leftTpl));
}

const Q_GLYPH = ["#########", "#########", "###....##", "##.....##", "##.....##", ".......##", "......###", "....#####", "...####..", "...###...", "....##...", "....##...", "....##...", ".........", "....##...", "....##..."];
const GLYPH_W = 9 / 29, GLYPH_H = 16 / 44;
const qGlyph = img(9, 16, 1, Float32Array.from(Q_GLYPH.join("").split("").map((ch) => (ch === "#" ? 1 : 0))));

/** How well the slot's white strokes match the '?' glyph (allowing small shifts). */
export function unknownScore(slot: Img): number {
  const up = crop(slot, 0, 0, slot.w, trunc(slot.h * 0.75));
  const { s, v, bg, w, h } = hsvRows(up);
  const m = img(w, h, 1, new Float32Array(w * h));
  let sum = 0;
  for (let y = 0; y < h; y++)
    for (let x = 0; x < w; x++) {
      const i = y * w + x;
      if (v[i] > bg[y] + 60 && v[i] > 150 && s[i] < 90) {
        m.data[i] = 1;
        sum++;
      }
    }
  const tw = Math.max(4, pyRoundInt(GLYPH_W * slot.w)), th = Math.max(6, pyRoundInt(GLYPH_H * slot.h));
  if (sum === 0 || th >= m.h || tw >= m.w) return 0.0;
  const res = matchTemplate(m, resize(qGlyph, tw, th, "area"));
  const xLo = Math.max(0, trunc(0.3 * slot.w - tw / 2)), xHi = Math.min(res.w, trunc(0.62 * slot.w - tw / 2) + 1);
  if (xHi <= xLo) return 0.0;
  let best = -Infinity;
  for (let y = 0; y < res.h; y++) for (let x = xLo; x < xHi; x++) best = Math.max(best, res.data[y * res.w + x]);
  return best;
}

/** 'D' dead, 'L' left the match, 'U' unknown ('?'), 'K' known and alive. */
export function classifySlot(slot: Img): string {
  if (empty(slot)) return "U";
  if (slotDeadScore(slot) > DEAD_THRESHOLD) return "D";
  if (leftScore(slot) > LEFT_THRESHOLD) return "L";
  return unknownScore(slot) > UNKNOWN_THRESHOLD ? "U" : "K";
}

/** Five letters, left to right: U unknown, K known/alive, D dead, L left the match. */
export const readRoster = (frame: Img, layout: Layout, side = "enemy") => layout.slots(side, frame.w, frame.h).map((b) => classifySlot(cropBox(frame, b))).join("");

// ---- the VS banner and the lineup screen -----------------------------------------------------------

export const VERSUS_BOX = [0.4, 0.2, 0.6, 0.33];
/** The big white "N VS M" banner is on screen (bright strokes with a dark edge, centred). */
export function versusPresent(frame: Img): boolean {
  const [x0, y0, x1, y1] = VERSUS_BOX;
  const r = crop(frame, trunc(x0 * frame.w), trunc(y0 * frame.h), trunc(x1 * frame.w), trunc(y1 * frame.h));
  if (empty(r)) return false;
  const g = gray(r);
  const c = cv();
  const er = withMats([g], (m) => {
    const o = new c.Mat(), k = c.Mat.ones(3, 3, c.CV_8U);
    try {
      c.erode(m, o, k);
      return fromMat(o);
    } finally {
      o.delete();
      k.delete();
    }
  });
  let n = 0, sx = 0, ymin = Infinity, ymax = -1;
  for (let y = 0; y < g.h; y++)
    for (let x = 0; x < g.w; x++) {
      const i = y * g.w + x;
      if (g.data[i] > 225 && g.data[i] - er.data[i] > 60) {
        n++;
        sx += x;
        ymin = Math.min(ymin, y);
        ymax = Math.max(ymax, y);
      }
    }
  const share = n / (g.w * g.h);
  if (!(0.004 < share && share < 0.08)) return false;
  const cx = sx / n / g.w;
  return 0.35 < cx && cx < 0.65 && ymax - ymin < 0.8 * g.h;
}

export const CARDS_X = [42, 284, 526, 768, 1010], CARD_W = 228, LIGHT_STRIP = 190, STRIP_Y = [512, 552];
export const x720 = (px: number, w: number) => pyRoundInt((px / 1280) * w);
export const y720 = (px: number, h: number) => pyRoundInt((px / 720) * h);

/** The five light player strips of the lineup screen are on screen. */
export function isLineup(frame: Img): boolean {
  const g = gray(frame), y0 = y720(STRIP_Y[0], frame.h), y1 = y720(STRIP_Y[1], frame.h);
  return CARDS_X.every((x) => {
    const a = x720(x + 20, frame.w), b = x720(x + CARD_W - 20, frame.w);
    let s = 0, n = 0;
    for (let y = y0; y < y1; y++) for (let xx = a; xx < b; xx++) {
      s += g.data[y * g.w + xx];
      n++;
    }
    return n > 0 && s / n > LIGHT_STRIP;
  });
}

// ---- gadget icons (lineup.read_icons) ------------------------------------------------------------

export const ICON_MIN = 0.6, STARTER_MIN = 0.4, ICON_W = 24, ICON_H = 18;
let gadgetTpl: Map<string, Float32Array> | null = null, footageGadgets = new Set<string>();

/** The white icon strokes of a gadget-row icon, cut to their box and resized to 24 x 18. */
export function iconMask(r: Img): Img | null {
  if (empty(r)) return null;
  const g = gray(r), bg = trunc(median(g.data));
  let n = 0, ymin = Infinity, ymax = -1, xmin = Infinity, xmax = -1;
  const m = new Uint8Array(g.w * g.h);
  for (let y = 0; y < g.h; y++)
    for (let x = 0; x < g.w; x++) {
      const v = g.data[y * g.w + x];
      if (v > bg + 50 && v > 140) {
        m[y * g.w + x] = 1;
        n++;
        ymin = Math.min(ymin, y);
        ymax = Math.max(ymax, y);
        xmin = Math.min(xmin, x);
        xmax = Math.max(xmax, x);
      }
    }
  if (n < 8) return null;
  const cw = xmax - xmin + 1, ch = ymax - ymin + 1, cut = img(cw, ch, 1, new Float32Array(cw * ch));
  for (let y = 0; y < ch; y++) for (let x = 0; x < cw; x++) cut.data[y * cw + x] = m[(ymin + y) * g.w + xmin + x];
  return resize(cut, ICON_W, ICON_H, "area");
}

/** [gadget, score] for a gadget-row icon (among `options` when given). */
export function classifyIcon(r: Img, options?: string[]): [string | null, number] {
  const m = iconMask(r);
  if (!m || !gadgetTpl || !gadgetTpl.size) return [null, 0.0];
  let best: [string | null, number] = [null, 0.0];
  for (const [key, t] of gadgetTpl) {
    const name = key.split("|")[0];
    if (options && !options.includes(name)) continue;
    const s = ncc32(m.data as Float32Array, t);
    if (s > best[1]) best = [name, s];
  }
  return best;
}

/** The best gadget for the icon left of each counter row ('' when none). */
export function readIcons(frame: Img, layout: Layout): Record<string, string> {
  const out: Record<string, string> = {};
  for (const k of ["icon_upper", "icon_lower"]) {
    const [name, score] = classifyIcon(cropBox(frame, layout.box(k, frame.w, frame.h)));
    const need = name && footageGadgets.has(name) ? ICON_MIN : STARTER_MIN;
    out[k] = name && score >= need ? name : "";
  }
  return out;
}

// ---- operator icons in the rosters (roster_icons.read_team) ---------------------------------------

export const SCALES = [0.9, 1.0, 1.1], OP_MIN_SCORE = 0.7, OP_MIN_MARGIN = 0.05, SAME_SLOT = 2.0, BADGE_H = 34;
const CROP_X = [6 / (34 * 1.185185), 32 / (34 * 1.185185)], CROP_Y = [6 / 34, 26 / 34];
let opFootage = new Map<string, Img>(), opStarters = new Map<string, Img>();
const startersBy = new Map<number, Map<string, Img>>(), scaled = new Map<string, Img>(), lastSlots = new Map<string, [Img, string]>();

export function clearIconCache(): void {
  scaled.clear();
  lastSlots.clear();
}

function starterTemplates(stretch: number): Map<string, Img> {
  if (!startersBy.has(stretch)) {
    const out = new Map<string, Img>();
    for (const [k, b] of opStarters) {
      const w = pyRoundInt(BADGE_H * stretch), big = resize(b, w, BADGE_H, "area");
      out.set(k, crop(big, pyRoundInt(CROP_X[0] * w), pyRoundInt(CROP_Y[0] * BADGE_H), pyRoundInt(CROP_X[1] * w), pyRoundInt(CROP_Y[1] * BADGE_H)));
    }
    startersBy.set(stretch, out);
  }
  return startersBy.get(stretch)!;
}
/** Footage-learned templates, plus starters for operators not seen in footage yet. */
export const allTemplates = (stretch: number) => new Map([...starterTemplates(stretch), ...opFootage]);

function to720(a: Img, h: number): Img {
  if (h === 720 || empty(a)) return a;
  const f = 720 / h;
  return resize(a, Math.max(1, pyRoundInt(a.w * f)), Math.max(1, pyRoundInt(a.h * f)), "area");
}

function resized(key: string, t: Img, s: number): Img {
  const k = `${key}|${s}`;
  if (!scaled.has(k)) scaled.set(k, resize(t, Math.max(4, pyRoundInt(t.w * s)), Math.max(4, pyRoundInt(t.h * s)), "area"));
  return scaled.get(k)!;
}

/** [operator slug, score] for one roster slot crop (720p scale), or [null, best score]. */
export function matchSlot(slot: Img, tpl: Map<string, Img>): [string | null, number] {
  if (empty(slot) || !tpl.size) return [null, 0.0];
  const scores: [number, string][] = [];
  for (const [slug, t] of tpl) {
    let best = -1.0;
    for (const s of SCALES) {
      const tt = resized(slug + (opFootage.has(slug) ? "|f" : "|s"), t, s);
      if (tt.h > slot.h || tt.w > slot.w) continue;
      best = Math.max(best, maxOf(matchTemplate(slot, tt)));
    }
    scores.push([best, slug]);
  }
  scores.sort((a, b) => b[0] - a[0] || (b[1] < a[1] ? -1 : b[1] > a[1] ? 1 : 0));
  const [top, slug] = scores[0], second = scores.length > 1 ? scores[1][0] : -1.0;
  return [top >= OP_MIN_SCORE && top - second >= OP_MIN_MARGIN ? slug : null, top];
}

/** 'slug,slug,,slug,slug' for the roster slots ('' where no icon matched). */
export function readTeam(frame: Img, layout: Layout, side = "own"): string {
  const tpl = allTemplates(layout.stretch);
  if (!tpl.size) return "";
  return layout.slots(side, frame.w, frame.h).map((b, i) => {
    let slot = to720(cropBox(frame, b), frame.h);
    slot = crop(slot, 0, 0, slot.w, trunc(slot.h * 0.8));
    const key = `${side}|${i}`, prev = lastSlots.get(key);
    if (prev && prev[0].w === slot.w && prev[0].h === slot.h && !empty(slot)) {
      let d = 0;
      for (let k = 0; k < slot.data.length; k++) d += Math.abs(prev[0].data[k] - slot.data[k]);
      if (d / slot.data.length < SAME_SLOT) return prev[1];
    }
    const r = matchSlot(slot, tpl)[0] || "";
    lastSlots.set(key, [slot, r]);
    return r;
  }).join(",");
}

// ---- assets ---------------------------------------------------------------------------------------

const asImg = (a: { shape: number[]; data: ArrayLike<number> }, float = false): Img =>
  img(a.shape[1], a.shape[0], a.shape[2] ?? 1, float ? Float32Array.from(a.data) : Uint8Array.from(a.data));

/** Load the templates the image readers use (gadgets, operator icons, the plug, the Lion icon). */
export async function loadReaderAssets(): Promise<void> {
  const dir = templateDir();
  const tryNpz = (f: string) => {
    try {
      return loadNpz(path.join(dir, f));
    } catch {
      return new Map();
    }
  };
  // gadgets: imported starters first, then footage ones, which replace a starter of the same name
  let g = new Map<string, Float32Array>();
  for (const f of ["gadgets_starter.npz", "gadgets.npz"]) {
    const got = tryNpz(f), seen = new Set([...got.keys()].map((k: string) => k.split("|")[0]));
    g = new Map([...g].filter(([k]) => !seen.has(k.split("|")[0])));
    for (const [k, a] of got) g.set(k, Float32Array.from(a.data));
  }
  gadgetTpl = g;
  footageGadgets = new Set([...tryNpz("gadgets.npz").keys()].map((k: string) => k.split("|")[0]));
  opFootage = new Map([...tryNpz("operator_icons.npz")].map(([k, a]) => [k, asImg(a)]));
  opStarters = new Map([...tryNpz("operator_icons_starter.npz")].map(([k, a]) => [k, asImg(a)]));
  startersBy.clear();
  clearIconCache();
  try {
    setLeftTemplate(asImg(loadNpy(path.join(dir, "roster_left.npy")), true));
  } catch {
    setLeftTemplate(null);
  }
  try {
    const sharp = require("sharp");
    const { data, info } = await sharp(path.join(dir, "lion_scan.png")).greyscale().raw().toBuffer({ resolveWithObject: true });
    setLionTemplate(img(info.width, info.height, 1, new Uint8Array(data)));
  } catch {
    setLionTemplate(null);
  }
}
