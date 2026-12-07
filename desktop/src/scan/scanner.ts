/**
 * Scanning a recording in the app (a port of `r6playbook scan`: cli.cmd_scan, reader.FrameReader,
 * calibrate.detect_layout, mark_drone_losses, refine_fights / densify, motion.fill_motion and
 * analyze_matches). Runs in the scanner window (WebCodecs decodes there); writes the same files as the
 * Python scan: <out>_frames.csv, _events.csv, _fights.csv, _plays.csv, _items.csv, _rounds.csv,
 * _meta.json, _report.html (and _m1, _m2... for a recording of several matches).
 */
import * as fs from "fs";
import { csvText } from "../core/csv";
import { pyRound } from "../core/py";
import { analyzeRows } from "./analyze";
import { matchMapName, resolveRows } from "./callouts";
import { build } from "./events";
import { findFights } from "./fights";
import { Img, cropBox, crop, gray, loadCv, median } from "./read/cv";
import * as d from "./read/detectors";
import { HudModel } from "./read/hud";
import { Layout, availableLayouts, loadLayout } from "./read/layout";
import { MOTION_GAP, estimate } from "./read/motion";
import * as o from "./read/ocr";
import * as st from "./read/status";
import { convertTime, VideoFrames } from "./video";

type Log = (l: string) => void;

// ---- the layout from the footage (calibrate.py) ----------------------------------------------------

/** The horizontal centre of the icon in a roster slot (fraction of its width), or null. */
function iconCentre(slot: Img): number | null {
  const top = crop(slot, 0, 0, slot.w, Math.trunc(slot.h * 0.75));
  if (!top.w || !top.h) return null;
  const g = gray(top), col = new Float64Array(g.w);
  let total = 0;
  for (let y = 0; y < g.h; y++) {
    const row = g.data.subarray(y * g.w, (y + 1) * g.w), m = median(row);
    for (let x = 0; x < g.w; x++) {
      const s = Math.abs(row[x] - m);
      if (s >= 40) {
        col[x] += s;
        total += s;
      }
    }
  }
  if (total < 1) return null;
  let acc = 0;
  for (let x = 0; x < g.w; x++) acc += col[x] * x;
  return acc / total / g.w;
}

const frameFits = (f: Img, lay: Layout) =>
  lay.slots("enemy", f.w, f.h).filter((b) => {
    const c = iconCentre(cropBox(f, b));
    return c !== null && 0.38 <= c && c <= 0.56;
  }).length >= 4;

/** The profile with the most evidence: frames that fit it, plus readable clocks. */
export function detectLayout(frames: Img[], ocrOn = true): [Layout, Record<string, number>] {
  const scores: Record<string, number> = {};
  for (const name of availableLayouts()) {
    const lay = loadLayout(name);
    let s = 0;
    for (const f of frames)
      if (frameFits(f, lay)) {
        s += 1;
        if (ocrOn && d.readClock(f, lay) !== null) s += 1;
      }
    scores[name] = s;
  }
  const best = Object.keys(scores).reduce((a, b) => (scores[b] > scores[a] ? b : a));
  if (scores[best] === 0) throw new Error(`could not recognise the HUD layout in these frames (available: ${Object.keys(scores).join(", ")})`);
  return [loadLayout(best), scores];
}

// ---- one frame into a row (reader.FrameReader) ------------------------------------------------------

const whiteMask = (a: Img, t = 200) => Uint8Array.from(gray(a).data, (v) => (v > t ? 1 : 0));
const share = (m: Uint8Array) => (m.length ? m.reduce((s, v) => s + v, 0) / m.length : 0);
function iou(a: Uint8Array, b: Uint8Array): [number, number] {
  let i = 0, u = 0;
  for (let k = 0; k < a.length; k++) {
    i += a[k] & b[k];
    u += a[k] | b[k];
  }
  return [i, u];
}

/** Reads one frame into a row; stateful, so the slow OCR readers run only when their text changed. */
export class FrameReader {
  private calloutMask: Uint8Array | null = null;
  private calloutText = "";
  private labelMask: Uint8Array | null = null;
  private labelText = "";
  private versusMask: Uint8Array | null = null;
  private versusText = "";
  private alertMask: Uint8Array | null = null;
  private alertText = "";
  private enemyKey: any = undefined;
  private enemyOps = "";
  private frames = 0;
  private lineup = new o.LineupReader();
  private objective = new o.ObjectiveReader();
  ocrCalls = 0;
  hudMs = 0; // time in the HUD model (the scan log's time breakdown)
  constructor(public layout: Layout, public useOcr = true, public hud: HudModel | null = null) {}

  private roi(f: Img, name: string) {
    return cropBox(f, this.layout.box(name, f.w, f.h));
  }

  private async callout(f: Img): Promise<string> {
    const m = whiteMask(this.roi(f, "callout")), prev = this.calloutMask;
    if (prev && prev.length === m.length) {
      const [i, u] = iou(m, prev);
      if (u === 0 || i / u >= 0.85) return this.calloutText;
    }
    this.calloutMask = m;
    this.ocrCalls++;
    this.calloutText = share(m) > 0.01 ? (await o.readCallout(f, this.layout)).join("|") : "";
    return this.calloutText;
  }

  private async roundLabel(f: Img): Promise<string> {
    const m = whiteMask(this.roi(f, "round_label")), prev = this.labelMask;
    if (prev && prev.length === m.length) {
      const [i, u] = iou(m, prev);
      if (u === 0 || i / u >= 0.85) return this.labelText;
    }
    this.labelMask = m;
    this.ocrCalls++;
    this.labelText = share(m) > 0.01 ? await o.readRoundLabel(f, this.layout) : "";
    return this.labelText;
  }

  private async versus(f: Img): Promise<string> {
    if (!d.versusPresent(f)) {
      this.versusMask = null;
      return "";
    }
    const [x0, y0, x1, y1] = d.VERSUS_BOX;
    const m = whiteMask(crop(f, Math.trunc(x0 * f.w), Math.trunc(y0 * f.h), Math.trunc(x1 * f.w), Math.trunc(y1 * f.h))), prev = this.versusMask;
    if (prev && prev.length === m.length) {
      const [i, u] = iou(m, prev);
      if (u && i / u >= 0.85) return this.versusText;
    }
    this.versusMask = m;
    this.ocrCalls++;
    this.versusText = await o.readVersus(f);
    return this.versusText;
  }

  /** The red alert line above the crosshair: OCR'd only while red text is there and its pixels changed. */
  private async alert(f: Img): Promise<string> {
    const m = st.alertMask(f, this.layout);
    if (!st.alertPresent(m)) {
      this.alertMask = null;
      return "";
    }
    const bits = m.data as Uint8Array, prev = this.alertMask;
    if (prev && prev.length === bits.length) {
      const [i, u] = iou(bits, prev);
      if (u && i / u >= 0.85) return this.alertText;
    }
    this.alertMask = bits;
    this.ocrCalls++;
    this.alertText = await st.readAlert(m);
    return this.alertText;
  }

  private async death(f: Img): Promise<string> {
    if (share(whiteMask(this.roi(f, "death"))) < 0.03) return "";
    this.ocrCalls++;
    return o.readDeath(f, this.layout);
  }

  private async popups(f: Img): Promise<string[]> {
    if (share(whiteMask(this.roi(f, "popups"), 220)) < 0.003) return [];
    this.ocrCalls++;
    return o.readPopups(f, this.layout);
  }

  private enemyOpsOf(f: Img, r: any): string {
    this.frames++;
    if (r.clock_s == null) return "";
    if (r.enemies !== this.enemyKey || this.frames % 10 === 0) {
      this.enemyKey = r.enemies;
      this.enemyOps = d.readTeam(f, this.layout, "enemy");
    }
    return this.enemyOps;
  }

  async read(f: Img): Promise<Record<string, any>> {
    const lay = this.layout;
    const r: Record<string, any> = {
      enemies: d.readRoster(f, lay, "enemy"), team_roster: d.readRoster(f, lay, "own"), drone_view: Number(d.isDroneView(f, lay)),
      drone_lost: Number(d.isDroneLost(f, lay)), lion_scan: Number(d.isLionScan(f, lay)), planted: Number(d.isPlanted(f, lay)),
      status: st.readStatus(f, lay),
    };
    const rows = d.weaponRows(f, lay);
    Object.assign(r, {
      clock_s: d.readClock(f, lay), unique: d.readCounter(f, lay, "unique"), row_upper: d.readCounter(f, lay, "row_upper"), row_lower: d.readCounter(f, lay, "row_lower"),
      health: d.readHealth(f, lay), ammo_1: d.readAmmo(f, lay, 1, rows), ammo_2: d.readAmmo(f, lay, 2, rows),
    });
    if (this.useOcr) {
      r.round_label = r.clock_s != null ? await this.roundLabel(f) : "";
      r.versus = r.clock_s != null ? await this.versus(f) : "";
      r.callout_raw = await this.callout(f);
      r.death = await this.death(f);
      // who killed the player: the operator named on the death card
      r.death_op = r.death ? await st.readDeathOp(f, lay) : "";
      if (r.death) this.ocrCalls++;
      r.alert = r.clock_s != null ? await this.alert(f) : "";
      if (!this.hud) r.popups = (await this.popups(f)).join("|");
      r.map_name = r.clock_s == null ? (await o.readMapName(f, lay)) || "" : "";
      r.lineup = await this.lineup.read(f);
      r.objective = r.lineup ? await this.objective.read(f) : "";
    }
    if (this.hud) {
      const t0 = performance.now();
      Object.assign(r, await this.hud.read(f));
      this.hudMs += performance.now() - t0;
    }
    Object.assign(r, d.readIcons(f, lay));
    r.team = r.clock_s != null ? d.readTeam(f, lay) : "";
    r.enemy_ops = this.enemyOpsOf(f, r);
    return r;
  }
}

// ---- the scan ---------------------------------------------------------------------------------------

export interface ScanOptions { fps?: number; fightFps?: number; start?: number; end?: number | null; layout?: string | null; useOcr?: boolean; hud?: HudModel | null; progress?: string | null; log?: Log; stop?: () => boolean }

/** The scan's progress for the app (r6playbook.progress): {stage, done, total}. */
export class Progress {
  done = 0;
  private last = 0;
  constructor(private file: string | null | undefined, public stage = "starting", public total = 0) {
    this.flush();
  }
  set(stage: string, total = 0) {
    [this.stage, this.total, this.done] = [stage, total, 0];
    this.flush();
  }
  step() {
    this.done++;
    if (Date.now() - this.last >= 1000) this.flush();
  }
  flush() {
    if (!this.file) return;
    this.last = Date.now();
    try {
      fs.writeFileSync(this.file + ".tmp", JSON.stringify({ stage: this.stage, done: this.done, total: this.total }));
      fs.renameSync(this.file + ".tmp", this.file);
    } catch {
      /* progress is a nicety */
    }
  }
  clear() {
    if (this.file) fs.rmSync(this.file, { force: true });
  }
}

const sampleTimes = (start: number, stop: number, duration: number, fps: number) => {
  const out: number[] = [];
  for (let k = 0; ; k++) {
    const t = Math.round((start + k / fps) * 1e4) / 1e4;
    if (t > stop + 1e-6 || t >= duration) break;
    out.push(t);
  }
  return out;
};
const r2 = (t: number) => Math.round(t * 100) / 100;

/** The red X shows only ~0.5 s: look between samples where a drone view ends (cli.mark_drone_losses). */
async function markDroneLosses(video: string, rows: any[], layout: Layout, step = 0.1): Promise<number> {
  const fr = new VideoFrames(video);
  let found = 0;
  try {
    for (let i = 0; i + 1 < rows.length; i++) {
      const [a, b] = [rows[i], rows[i + 1]];
      if (!(a.drone_view && !b.drone_view)) continue;
      if (a.drone_lost) {
        found++;
        continue;
      }
      for (let t = a.video_s; t < b.video_s; t += step) {
        const f = await fr.at(t);
        if (f && d.isDroneLost(f, layout)) {
          a.drone_lost = 1;
          found++;
          break;
        }
      }
    }
  } finally {
    fr.close();
  }
  return found;
}

/** Fights found on the scan, read again at fightFps (refine_fights + densify). */
async function refineFights(video: string, rows: any[], layout: Layout, fightFps: number, fps: number, useOcr: boolean, hud: HudModel | null, log: Log): Promise<void> {
  if (!fightFps || fightFps <= fps) return;
  const first = rows.map((r) => ({ ...r }));
  resolveRows(first, null);
  const [, events] = build(first, null);
  const windows: [number, number][] = [];
  for (const f of findFights(first, events)) {
    const lo = f.start_s - 2.5, hi = f.end_s + 2.5;
    if (windows.length && lo <= windows[windows.length - 1][1]) windows[windows.length - 1][1] = Math.max(windows[windows.length - 1][1], hi);
    else windows.push([lo, hi]);
  }
  const gap = 1 / fightFps, times = rows.map((r) => r.video_s).sort((a, b) => a - b), targets: number[] = [];
  for (const [a, b] of windows) {
    const inside = times.filter((t) => a <= t && t <= b);
    for (let i = 0; i + 1 < inside.length; i++) {
      const [t0, t1] = [inside[i], inside[i + 1]];
      if (t1 - t0 > gap * 1.5) {
        const k = Math.round((t1 - t0) / gap);
        for (let j = 1; j < k; j++) targets.push(r2(t0 + ((t1 - t0) * j) / k));
      }
    }
  }
  if (!targets.length) return;
  const reader = new FrameReader(layout, useOcr, hud), fr = new VideoFrames(video);
  let added = 0;
  try {
    for (const t of [...new Set(targets)].sort((a, b) => a - b)) {
      const f = await fr.at(t);
      if (!f) continue;
      rows.push({ video_s: t, ...(await reader.read(f)) });
      added++;
    }
  } finally {
    fr.close();
  }
  rows.sort((a, b) => a.video_s - b.video_s);
  log(`fights re-read at ${fightFps} fps: ${windows.length} windows, ${added} extra frames`);
}

/** The 'motion' column where the main read didn't give it (motion.fill_motion). */
async function fillMotion(video: string, rows: any[], layout: Layout): Promise<number> {
  let n = 0;
  const todo = rows.filter((r) => !r.motion).sort((a, b) => a.video_s - b.video_s);
  for (const r of todo) {
    const pre = r._motion;
    delete r._motion;
    if (r.drone_view) r.motion = "drone";
    else if (pre !== undefined) {
      r.motion = pre;
      n++;
    }
  }
  for (const r of rows) delete r._motion;
  const rest = todo.filter((r) => !r.motion);
  if (!rest.length) return n;
  const fr = new VideoFrames(video);
  try {
    for (const r of rest) {
      const a0 = await fr.at(r.video_s);
      const a = a0 ? { ...a0, data: a0.data.slice() } : null;
      const b = await fr.at(r.video_s + MOTION_GAP);
      r.motion = a && b ? estimate(a, b, layout).state : "unclear";
      n++;
    }
  } finally {
    fr.close();
  }
  return n;
}

/** One recording can hold several matches: a new one starts where operator select names another map. */
export function splitMatches(rows: any[]): any[][] {
  const cuts: number[] = [];
  let current: string | null = null;
  rows.forEach((r, i) => {
    const m = r.map_name ? matchMapName(r.map_name) : null;
    if (m && m !== current) {
      if (current !== null) cuts.push(i);
      current = m;
    }
  });
  const bounds = [0, ...cuts, rows.length];
  return bounds.slice(0, -1).map((a, i) => rows.slice(a, bounds[i + 1])).filter((p) => p.length);
}

/** The HUD layout of a recording (from 12 frames across [start, end]) and its length. */
export async function scanLayout(video: string, opts: { start?: number; end?: number | null; useOcr?: boolean; log?: Log } = {}): Promise<{ layout: string; duration: number; start: number; end: number }> {
  const log = opts.log || (() => {}), useOcr = opts.useOcr ?? true;
  await loadCv();
  await d.loadReaderAssets();
  if (useOcr) await o.startOcr();
  const src = new VideoFrames(video);
  try {
    const start = opts.start ?? 0, end = opts.end ?? src.duration;
    const sample: Img[] = [];
    for (let k = 0; k < 12; k++) {
      const f = await src.at(start + ((end - start) * (k + 0.5)) / 12);
      if (f) sample.push({ ...f, data: f.data.slice() });
    }
    const [lay, scores] = detectLayout(sample, useOcr);
    log("layout scores: " + Object.entries(scores).map(([k, v]) => `${k}=${v}`).join(", "));
    log(`layout: ${lay.name}  video: ${src.width}x${src.height}`);
    return { layout: lay.name, duration: src.duration, start, end };
  } finally {
    src.close();
  }
}

/** Reads one part of a recording, [start, end], into rows (motion included): reader.read_chunk.
 * Each part has its own reader state, as each of Python's parallel parts does. */
export async function readPart(video: string, layoutName: string, start: number, end: number, opts: { fps?: number; useOcr?: boolean; hud?: HudModel | null; progress?: string | null; log?: Log; stop?: () => boolean } = {}): Promise<any[]> {
  const fps = opts.fps ?? 2.0, useOcr = opts.useOcr ?? true, hud = opts.hud ?? null;
  await loadCv();
  await d.loadReaderAssets();
  if (useOcr) await o.startOcr();
  const layout = loadLayout(layoutName);
  const src = new VideoFrames(video);
  try {
    const reader = new FrameReader(layout, useOcr, hud);
    const times = sampleTimes(start, end, src.duration, fps);
    const prog = new Progress(opts.progress, "reading", times.length);
    const rows: any[] = [];
    const t0 = Date.now();
    const ms = { decode: 0, read: 0, motion: 0 }, ocr0 = o.ocrTime.ms, conv0 = convertTime.ms, copy0 = convertTime.copy;
    // the frames come in order (one at() at a time), each fetched while the one before is being read:
    // decoding and the copy from the graphics card run alongside the HUD model and OCR
    const motionAt = (t: number) => (t + MOTION_GAP < src.duration ? src.at(t + MOTION_GAP) : Promise.resolve(null));
    let next: Promise<Img | null> | null = times.length ? src.at(times[0]) : null;
    for (let i = 0; i < times.length; i++) {
      const t = times[i];
      if (opts.stop?.()) throw new Error("stopped");
      let t1 = performance.now();
      const f0 = await next!;
      if (!f0) break;
      const f = { ...f0, data: f0.data.slice() };
      ms.decode += performance.now() - t1;
      const laterP = motionAt(t);
      t1 = performance.now();
      const row: any = { video_s: r2(t), ...(await reader.read(f)) };
      ms.read += performance.now() - t1;
      t1 = performance.now();
      const later = await laterP;
      ms.decode += performance.now() - t1;
      next = i + 1 < times.length ? src.at(times[i + 1]) : null; // (later's pixels are its own: at() makes a new image each time)
      t1 = performance.now();
      row._motion = later ? estimate(f, later, layout).state : "unclear";
      ms.motion += performance.now() - t1;
      rows.push(row);
      prog.step();
    }
    await next?.catch(() => null); // (a fetch started for a frame that wasn't needed)
    prog.done = prog.total;
    prog.flush();
    opts.log?.(`${rows.length} frames from ${start}-${end} s in ${((Date.now() - t0) / 1000).toFixed(1)}s (${reader.ocrCalls} OCR calls)`);
    const ocrMs = o.ocrTime.ms - ocr0, s_ = (x: number) => (x / 1000).toFixed(1) + "s";
    opts.log?.(`  time: waiting for frames ${s_(ms.decode)} (to BGR ${s_(convertTime.ms - conv0)}, of it copying ${s_(convertTime.copy - copy0)}, ${src.lastFormat}), reading ${s_(ms.read)} (OCR ${s_(ocrMs)}, HUD model ${hud ? `${s_(reader.hudMs)} on ${hud.device}` : "off"}, the rest ${s_(ms.read - ocrMs - reader.hudMs)}), motion ${s_(ms.motion)}`);
    return rows;
  } finally {
    src.close();
  }
}

/** After reading: drone losses, fights re-read densely, motion, and the analysis written beside out.
 * Returns how many matches the recording held. */
export async function finishScan(video: string, out: string, rows: any[], layoutName: string, opts: { fps?: number; fightFps?: number; useOcr?: boolean; hud?: HudModel | null; progress?: string | null; log?: Log } = {}): Promise<number> {
  const log = opts.log || (() => {}), fps = opts.fps ?? 2.0, fightFps = opts.fightFps ?? 4.0, useOcr = opts.useOcr ?? true, hud = opts.hud ?? null;
  await loadCv();
  await d.loadReaderAssets();
  if (useOcr) await o.startOcr();
  const layout = loadLayout(layoutName);
  rows.sort((a, b) => a.video_s - b.video_s);
  const prog = new Progress(opts.progress, "drones");
  const lost = await markDroneLosses(video, rows, layout);
  log(`${rows.length} frames, ${lost} drone(s) destroyed while watched`);
  prog.set("fights");
  await refineFights(video, rows, layout, fightFps, fps, useOcr, hud, log);
  prog.set("motion");
  const n = await fillMotion(video, rows, layout);
  log(`motion read on ${n} frames`);
  prog.set("analysis");
  const parts = splitMatches(rows);
  if (parts.length === 1) analyzeRows(rows, out, { video, log });
  else {
    log(`${parts.length} matches in this recording (the map changes on operator select)`);
    parts.forEach((p, i) => analyzeRows(p, `${out}_m${i + 1}`, { video, log }));
    fs.writeFileSync(out + "_frames.csv", csvText(rows));
  }
  prog.clear();
  return parts.length;
}

/** The parts a scan of [start, end] is read in: consecutive, on the sampling grid, so their rows
 * are the frames one pass would read (reader.scan_parallel). [[start, end], ...] */
export function scanParts(start: number, end: number, fps: number, jobs: number): [number, number][] {
  const step = 1 / fps, n = Math.trunc((end - start) / step) + 1;
  const cuts = [...Array.from({ length: jobs }, (_, k) => start + pyRound((k * n) / jobs) * step), end + step];
  const out: [number, number][] = [];
  for (let i = 0; i < jobs; i++) {
    const [a, b] = [cuts[i], cuts[i + 1]];
    if (b - step / 2 >= a) out.push([pyRound(a, 4), pyRound(b - step / 2, 4)]);
  }
  return out;
}

/** Scan a recording into <out>_*.csv, meta and report, in one pass. Returns how many matches it held. */
export async function scanVideo(video: string, out: string, opts: ScanOptions = {}): Promise<number> {
  const log = opts.log || (() => {});
  const prog = new Progress(opts.progress);
  let layout = opts.layout || null, end = opts.end ?? Infinity; // to the end of the video
  const start = opts.start ?? 0;
  if (!layout) {
    const l = await scanLayout(video, { start, end: opts.end, useOcr: opts.useOcr, log });
    [layout, end] = [l.layout, l.end];
  }
  if (opts.hud) log(`HUD model on ${opts.hud.device}`);
  prog.set("reading");
  const rows = await readPart(video, layout, start, end, { ...opts, progress: opts.progress ? opts.progress + ".p0" : null, log });
  const n = await finishScan(video, out, rows, layout, { ...opts, log });
  fs.rmSync((opts.progress || "") + ".p0", { force: true });
  return n;
}
