/**
 * Status effects on the player's own HUD (a port of r6playbook/status.py; docs/plan_detection_scoring.md):
 * the status slots right of the health bar (blue ring: an ally's buff, red ring: an enemy's debuff,
 * the glyph says whose), the red alert line above the crosshair, and the killer's operator on the
 * death card. Read after the match from the player's own recording, never live.
 */
import * as path from "path";
import { Img, cropBox, gray, img, median, resize, resizeBy } from "./cv";
import { templateDir } from "./digits";
import { Layout } from "./layout";
import { ncc32 } from "./np32";
import { loadNpz } from "./npy";
import { matchOperator, ocr, prep } from "./ocr";

export const GLYPH_W = 20, GLYPH_H = 20, STATUS_MIN = 0.75, RING_MIN = 0.03, GLYPH_PX = 8, DARK_DISC = 80, GREY_DISC = 110, ALERT_MIN = 0.004, ALERT_PX = 40;

/** Which ring an icon comes with: a match in the other colour is a misread. */
export const BUFFS = new Set(["finka", "rook", "kona", "mute", "doc"]), DEBUFFS = new Set(["lion", "snake", "dokkaebi", "deimos", "grim", "jackal"]);
/** A white ring: Doc's heal has the player targeted (blue once it heals). */
export const WHITE = new Set(["doc"]);

export const ALERTS: [string, RegExp][] = [
  ["lion_pinged", /LION|EEONE|ONED/],
  ["revealed_to_deimos", /DEIMOS|REVEALED/],
  ["spotted_by_scan", /SPOTTED|BYSCAN/],
];

let templates: [string, Float32Array][] | null = null;

/** templates/status_icons.npz, in the zip's order (as NumPy's z.files). */
export function statusTemplates(): [string, Float32Array][] {
  if (!templates) {
    try {
      templates = [...loadNpz(path.join(templateDir(), "status_icons.npz"))].map(([k, a]) => [k, Float32Array.from(a.data as ArrayLike<number>)]);
    } catch {
      templates = [];
    }
  }
  return templates;
}
export const setStatusTemplates = (t: [string, Float32Array][] | null) => (templates = t);

/** [red, blue] masks of the HUD's saturated status colours (BGR image). */
export function colourMasks(a: Img): [Uint8Array, Uint8Array] {
  const n = a.w * a.h, red = new Uint8Array(n), blue = new Uint8Array(n), d = a.data;
  for (let i = 0; i < n; i++) {
    const b = d[i * 3], g = d[i * 3 + 1], r = d[i * 3 + 2];
    red[i] = r >= 150 && r - Math.max(g, b) >= 70 ? 1 : 0;
    blue[i] = b >= 150 && b - r >= 90 ? 1 : 0;
  }
  return [red, blue];
}

/** Near-white pixels (a white status ring). */
export function whiteMask(a: Img): Uint8Array {
  const n = a.w * a.h, out = new Uint8Array(n), d = a.data;
  for (let i = 0; i < n; i++) {
    const b = d[i * 3], g = d[i * 3 + 1], r = d[i * 3 + 2], hi = Math.max(b, g, r), lo = Math.min(b, g, r);
    out[i] = lo >= 190 && hi - lo <= 40 ? 1 : 0;
  }
  return out;
}

/** The coloured glyph strokes in a slot's inner box (its inscribed ellipse), resized. */
export function glyphMask(inner: Img): Img | null {
  if (inner.w * inner.h === 0) return null;
  const [red, blue] = colourMasks(inner), w = inner.w, h = inner.h;
  // only the ellipse inside the box: not the ring's arcs in the corners
  const on = new Uint8Array(w * h);
  for (let y = 0; y < h; y++)
    for (let x = 0; x < w; x++) {
      const dx = (x + 0.5 - w / 2) / (w / 2), dy = (y + 0.5 - h / 2) / (h / 2);
      on[y * w + x] = (red[y * w + x] || blue[y * w + x]) && dx * dx + dy * dy <= 1.0 ? 1 : 0;
    }
  let n = 0;
  for (let k = 0; k < on.length; k++) n += on[k];
  if (n < GLYPH_PX) return null;
  // the whole disc, not the glyph's own box: a glyph with a piece missing keeps its scale
  return resize(img(w, h, 1, Float32Array.from(on)), GLYPH_W, GLYPH_H, "area");
}

export function classifyGlyph(m: Img): [string | null, number] {
  let best: [string | null, number] = [null, 0.0];
  for (const [key, t] of statusTemplates()) {
    const s = ncc32(m.data as Float32Array, t);
    if (s > best[1]) best = [key.split("|")[0], s];
  }
  return best;
}

type Box = [number, number, number, number];

/** "name:colour" for one slot ("" when empty); colour r or b, plus g for a light grey disc. */
export function readSlot(frame: Img, outer: Box, inner: Box): string {
  const win = cropBox(frame, outer);
  if (win.w * win.h === 0) return "";
  const [red, blue] = colourMasks(win);
  const ix0 = Math.max(0, inner[0] - outer[0]), iy0 = Math.max(0, inner[1] - outer[1]);
  const ix1 = Math.max(0, inner[2] - outer[0]), iy1 = Math.max(0, inner[3] - outer[1]);
  const white = whiteMask(win);
  let area = 0, nr = 0, nb = 0, nw = 0;
  for (let y = 0; y < win.h; y++)
    for (let x = 0; x < win.w; x++) {
      if (y >= iy0 && y < iy1 && x >= ix0 && x < ix1) continue;
      area++;
      nr += red[y * win.w + x];
      nb += blue[y * win.w + x];
      nw += white[y * win.w + x];
    }
  if (area === 0) return "";
  let colour: string;
  if (Math.max(nr, nb) >= RING_MIN * area) colour = nr >= nb ? "r" : "b";
  else if (nw >= RING_MIN * area) colour = "w"; // only for an icon that comes with a white ring (WHITE)
  else return "";
  const ins = cropBox(frame, inner), m = glyphMask(ins);
  if (!m) return "";
  const [name, score] = classifyGlyph(m);
  const known = Boolean(name) && score >= STATUS_MIN && (colour === "b" ? BUFFS : colour === "r" ? DEBUFFS : WHITE).has(name!);
  if (colour === "w" && !known) return ""; // white is everywhere in the background: only a recognised icon counts
  const med = Math.trunc(median(gray(ins).data));
  if (!known && med >= DARK_DISC) return ""; // an unrecognised glyph must sit on the dark disc
  return `${known ? name : "?"}:${colour}${med >= GREY_DISC ? "g" : ""}`;
}

/** The status slots left to right, "|"-joined; the first empty slot ends the list. */
export function readStatus(frame: Img, layout: Layout): string {
  const out: string[] = [];
  for (const [outer, inner] of layout.statusSlots(frame.w, frame.h)) {
    const s = readSlot(frame, outer, inner);
    if (!s) break;
    out.push(s);
  }
  return out.join("|");
}

/** The red-text mask of the alert line (w x h, 0/1). */
export function alertMask(frame: Img, layout: Layout): Img {
  const a = cropBox(frame, layout.box("alert", frame.w, frame.h));
  return img(a.w, a.h, 1, colourMasks(a)[0]);
}

export function alertPresent(m: Img): boolean {
  let n = 0;
  for (let i = 0; i < m.data.length; i++) n += m.data[i];
  return n >= ALERT_PX && n >= ALERT_MIN * m.w * m.h;
}

export function alertKey(text: string): string {
  const letters = (text || "").toUpperCase().replace(/[^A-Z]/g, "");
  if (letters.length < 4) return "";
  for (const [key, rx] of ALERTS) if (rx.test(letters)) return key;
  return "other";
}

/** The alert line's key from its red-text mask (OCR). */
export async function readAlert(m: Img): Promise<string> {
  if (!alertPresent(m)) return "";
  let ymin = Infinity, ymax = -1, xmin = Infinity, xmax = -1;
  for (let y = 0; y < m.h; y++)
    for (let x = 0; x < m.w; x++)
      if (m.data[y * m.w + x]) {
        ymin = Math.min(ymin, y);
        ymax = Math.max(ymax, y);
        xmin = Math.min(xmin, x);
        xmax = Math.max(xmax, x);
      }
  const y0 = Math.max(0, ymin - 2), y1 = Math.min(m.h, ymax + 3), x0 = Math.max(0, xmin - 2), x1 = Math.min(m.w, xmax + 3);
  const g = img(x1 - x0, y1 - y0, 1);
  for (let y = y0; y < y1; y++) for (let x = x0; x < x1; x++) g.data[(y - y0) * g.w + x - x0] = m.data[y * m.w + x] ? 0 : 255;
  const big = resizeBy(g, 3, 3, "cubic");
  const out = img(big.w + 20, big.h + 20, 1);
  out.data.fill(255);
  for (let y = 0; y < big.h; y++) out.data.set(big.data.subarray(y * big.w, (y + 1) * big.w), (y + 10) * out.w + 10);
  return alertKey(await ocr(out, 7));
}

/** The killer's operator on the death card ("" when it can't be read). */
export async function readDeathOp(frame: Img, layout: Layout): Promise<string> {
  const t = await ocr(prep(cropBox(frame, layout.box("death_op", frame.w, frame.h)), 3), 7);
  return matchOperator(t) || "";
}
