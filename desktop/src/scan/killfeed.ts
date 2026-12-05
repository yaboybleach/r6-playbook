/**
 * Kill feed entries followed over time, so each kill counts once (a port of r6playbook/killfeed.py;
 * see there for how entries move and how a track is judged real).
 */
import { pyRound } from "../core/py";

export const TRACK_GAP = 1.6, WIDTH_TOL = 0.02, ROW = 0.03, MIN_CONF = 0.45, MIN_SEEN = 3, SURE_CONF = 0.8, SURE_TWICE = 0.88, MAX_LIFE = 6.0, SLIDING = 0.995;

export type Box = [string, number, number, number, number, number]; // side, conf, x0, y0, x1, y1
export class Track {
  votes: Record<string, number> = { E: 0, A: 0 };
  seen = 0;
  best = 0;
  constructor(public first: number, public last: number, public y: number, public width: number | null) {}
  get side() {
    return this.votes.E >= this.votes.A ? "E" : "A";
  }
  get real() {
    return this.best >= SURE_CONF && (this.seen >= MIN_SEEN || (this.seen >= 2 && this.best >= SURE_TWICE));
  }
}

interface Merged { x0: number; x1: number; y0: number; y1: number; conf: number; votes: Record<string, number> }

function merge(boxes: Box[]): Merged[] {
  const rows: Merged[] = [];
  for (const [side, conf, x0, y0, x1, y1] of [...boxes].sort((a, b) => b[1] - a[1])) {
    if (conf < MIN_CONF) continue;
    const r = rows.find((r) => Math.min(y1, r.y1) - Math.max(y0, r.y0) > 0.5 * (y1 - y0));
    if (r) r.votes[side] = Math.max(r.votes[side] ?? 0, conf);
    else rows.push({ x0, x1, y0, y1, conf, votes: { [side]: conf } });
  }
  return rows;
}

function cost(b: Merged, w: number | null, k: Track, t: number): number | null {
  const dy = k.y - b.y0;
  if (Math.abs(dy) > 2.5 * ROW || t - k.first > MAX_LIFE) return null;
  let dw: number;
  if (w !== null && k.width !== null) {
    dw = Math.abs(w - k.width);
    if (dw > WIDTH_TOL) return null;
  } else dw = WIDTH_TOL / 2;
  return dw / WIDTH_TOL + Math.abs(dy) / ROW;
}

export function track(frames: { t: number; kf: Box[] }[]): Track[] {
  const tracks: Track[] = [];
  for (const fr of frames) {
    const t = fr.t;
    const active = tracks.filter((k) => t - k.last <= TRACK_GAP);
    const boxes = merge(fr.kf);
    const widths = boxes.map((b) => (b.x1 >= SLIDING ? null : b.x1 - b.x0));
    const pairs: [number, number, number][] = [];
    boxes.forEach((b, i) =>
      active.forEach((k, j) => {
        const c = cost(b, widths[i], k, t);
        if (c !== null) pairs.push([c, i, j]);
      }),
    );
    pairs.sort((a, b) => a[0] - b[0] || a[1] - b[1] || a[2] - b[2]);
    const got = new Map<number, Track>(), used = new Set<number>();
    for (const [, i, j] of pairs)
      if (!got.has(i) && !used.has(j)) {
        got.set(i, active[j]);
        used.add(j);
      }
    boxes.forEach((b, i) => {
      let k = got.get(i);
      if (!k) {
        k = new Track(t, t, b.y0, widths[i]);
        tracks.push(k);
      }
      k.last = t;
      k.y = b.y0;
      if (widths[i] !== null && k.width === null) k.width = widths[i];
      k.seen += 1;
      k.best = Math.max(k.best, b.conf);
      for (const [s, c] of Object.entries(b.votes)) k.votes[s] = (k.votes[s] ?? 0) + c;
    });
  }
  return join(tracks);
}

function join(tracks: Track[]): Track[] {
  const out: Track[] = [];
  for (const k of [...tracks].sort((a, b) => a.first - b.first)) {
    const prev = [...out].reverse().find(
      (p) => k.first - p.last >= 0 && k.first - p.last <= TRACK_GAP && p.side === k.side && k.last - p.first <= MAX_LIFE &&
        p.width !== null && k.width !== null && Math.abs(p.width - k.width) <= WIDTH_TOL && Math.abs(k.y - p.y) <= 2.5 * ROW,
    );
    if (!prev) {
      out.push(k);
      continue;
    }
    [prev.last, prev.y, prev.seen, prev.best] = [k.last, k.y, prev.seen + k.seen, Math.max(prev.best, k.best)];
    for (const [s, c] of Object.entries(k.votes)) prev.votes[s] = (prev.votes[s] ?? 0) + c;
  }
  return out;
}

/** Kill feed deaths: [{video_s (first seen), side E/A, conf, seen}] for real tracks. */
export function kills(frames: { t: number; kf: Box[] }[], liveAt?: (t: number) => boolean): any[] {
  return track(frames)
    .filter((k) => k.real && (!liveAt || liveAt(k.first)))
    .map((k) => ({ video_s: k.first, side: k.side, conf: pyRound(k.best, 2), seen: k.seen }))
    .sort((a, b) => a.video_s - b.video_s);
}

// 'kf_boxes' column: "E91:744,261,959,292|A88:..." (side, confidence %, coords in thousandths),
// "-" for an empty feed, None/"" when the frame wasn't read.
export function encodeBoxes(boxes: Box[] | null | undefined): string {
  if (!boxes || !boxes.length) return "-";
  return boxes.map(([s, c, ...xy]) => `${s}${pyRound(c * 100)}:` + xy.map((v) => String(pyRound(v * 1000))).join(",")).join("|");
}

export function decodeBoxes(text: any): Box[] | null {
  if (text == null || text === "") return null;
  if (text === "-") return [];
  return String(text).split("|").map((part) => {
    const [head, coords] = part.split(":");
    const [x0, y0, x1, y1] = coords.split(",").map((v) => parseInt(v, 10) / 1000);
    return [head[0], parseInt(head.slice(1), 10) / 100, x0, y0, x1, y1] as Box;
  });
}

export function framesFromRows(rows: any[]): { t: number; kf: Box[] }[] {
  const out: { t: number; kf: Box[] }[] = [];
  for (const r of rows) {
    const b = decodeBoxes(r.kf_boxes);
    if (b !== null) out.push({ t: r.video_s, kf: b });
  }
  return out;
}
