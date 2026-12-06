/**
 * The app's background side (a port of r6playbook/app/service.py's stateful parts): settings
 * writes, the log, the scan queue, renaming scanned recordings, the history, re-scoring, the play
 * caller and the status the page polls. The Electron side (main.ts) gives it what only it can do:
 * the scanner windows, Overwolf's recorder, the hotkeys and the windows.
 *
 * Scans read finished recordings only, one at a time, and (unless the player says otherwise) only
 * once Siege is closed, so a scan never competes with the game.
 */
import * as fs from "fs";
import * as path from "path";
import { readCsv } from "../core/csv";
import { UserError } from "../core/errors";
import * as history from "../core/history";
import { ACTIONS, NUMPAD } from "../core/hotkeys";
import { mapTitle } from "../core/maps";
import { mp4Duration } from "../core/mp4";
import * as playbook from "../core/playbook";
import { isoLocal, pyRound } from "../core/py";
import { isFragmented, remux } from "../core/remux";
import { stored } from "../core/replays";
import { writeZip } from "../core/zip";
import * as snapshot from "../core/snapshot";
import * as team from "../core/team";
import { rescore, replayRef } from "../scan/analyze";
import { availableMaps } from "../scan/callouts";
import { REPORT_V } from "../scan/report";
import * as messages from "../core/messages";
import * as coach from "./coach";
import { messagesRead } from "./teamService";
import { exists, json, links, playedAt } from "./routes/matches";
import { cleanSettings, loadSettings, VIDEOS, writeSettings } from "./settings";

export const SCAN_POLL_S = 15;
export const LOG_MAX = 2_000_000;
export const CALLER_SLOTS = 9;
export const UNDO_S = 180; // Numpad 0 takes back a call this recent

/** One scan, as the Electron side runs it: done resolves when it finished, rejects on failure. */
export interface ScanTask { done: Promise<void>; cancel(): void }

export interface Hooks {
  /** Siege is running (scans wait until it isn't). */
  gameRunning(): boolean;
  /** Run a scan in scanner windows, read in `jobs` parts at once (its lines go to log). */
  runScan(video: string, out: string, progress: string, log: (line: string) => void, jobs: number): ScanTask;
  /** Overwolf's recorder, as it last reported: null when there's no recorder. */
  recorder(): { siege: boolean; in_match: boolean; started: string | null } | null;
  /** Start or end the recording ("start", "end"). */
  record(what: string): void;
  /** Read Siege's game event logs into match records (core/gepMatch). */
  importMatches(why: string): void;
  /** Save the snapshot to the team folder (teamService.writeSnapshot). */
  snapshot(force: boolean): any;
  /** The hotkeys' state: {action: "ok" | why not}, "numpad": "held" | "not held". */
  hotkeyStatus(): Record<string, string>;
  /** The hotkeys changed in the settings. */
  rebindHotkeys(): void;
  /** Something the page shows changed. */
  changed(): void;
  /** A Windows notification. */
  notify(title: string, text: string): void;
}

interface Job { video: string; out: string; started: string; progress: string; task: ScanTask | null; running: boolean; jobs: number; stopped?: boolean; cancelled?: boolean; ok?: boolean }

const stemOf = (f: string) => path.parse(f).name;
const real = (f: string) => {
  try {
    return fs.realpathSync.native(f);
  } catch {
    return path.resolve(f);
  }
};
const fileExists = (f: string) => {
  try {
    return fs.statSync(f).isFile();
  } catch {
    return false;
  }
};
const nowIso = () => isoLocal(new Date(), "seconds");
const hhmmss = (d = new Date()) => [d.getHours(), d.getMinutes(), d.getSeconds()].map((n) => String(n).padStart(2, "0")).join(":");

// ---- scan progress (r6playbook/progress.py) --------------------------------------------------------

export const STAGES: Record<string, [number, number]> = {
  starting: [0.0, 0.03], reading: [0.03, 0.65], drones: [0.65, 0.67], fights: [0.67, 0.79], motion: [0.79, 0.81], listening: [0.81, 0.98], analysis: [0.98, 1.0],
};
export const LABELS: Record<string, string> = {
  starting: "starting", reading: "reading the HUD", drones: "checking drone views", fights: "re-reading fights", motion: "reading motion",
  listening: "listening for callouts", analysis: "scoring plays",
};
export const DEFAULT_RATE = 0.3; // seconds of scanning per second of video, before this PC has timed a scan

/** {stage: label, percent} from a scan's progress file; null when there isn't one. */
export function overall(file: string): { stage: string; percent: number } | null {
  let main: any;
  try {
    main = JSON.parse(fs.readFileSync(file, "utf8"));
  } catch {
    return null;
  }
  const stage = main.stage || "starting";
  let done = main.done || 0, total = main.total || 0;
  if (stage === "reading") {
    // the parallel parts carry the counts (<file>.p0, .p1, ...)
    const dir = path.dirname(file), base = path.basename(file);
    let parts: any[] = [];
    try {
      parts = fs.readdirSync(dir).filter((f) => f.startsWith(base + ".p") && !f.includes(".tmp")).map((f) => {
        try {
          return JSON.parse(fs.readFileSync(path.join(dir, f), "utf8"));
        } catch {
          return null;
        }
      }).filter(Boolean);
    } catch {
      /* no parts */
    }
    if (parts.length) [done, total] = [parts.reduce((a, x) => a + (x.done || 0), 0), parts.reduce((a, x) => a + (x.total || 0), 0)];
  }
  const [lo, hi] = STAGES[stage] || [0, 1];
  const frac = lo + (hi - lo) * (total ? Math.min(1, done / total) : 0);
  return { stage: LABELS[stage] || stage, percent: pyRound(100 * frac) };
}

/** Seconds per second of video: the median of the last few timed scans on this PC. */
export function scanRate(folder: string, last = 5, jobs: number | null = null): number {
  let rows: any[] = [];
  try {
    for (const f of fs.readdirSync(folder).filter((f) => f.endsWith("_timing.json"))) {
      try {
        const t = JSON.parse(fs.readFileSync(path.join(folder, f), "utf8"));
        if (Number(t.video_s) > 60 && Number(t.scan_s) > 0) rows.push(t);
      } catch {
        /* a broken file */
      }
    }
  } catch {
    return DEFAULT_RATE;
  }
  if (jobs !== null && rows.filter((t) => t.jobs === jobs).length >= 2) rows = rows.filter((t) => t.jobs === jobs);
  rows = rows.sort((a, b) => (a.at || 0) - (b.at || 0)).slice(-last);
  if (!rows.length) return DEFAULT_RATE;
  const rates = rows.map((t) => Number(t.scan_s) / Number(t.video_s)).sort((a, b) => a - b);
  return rates[Math.floor(rates.length / 2)];
}

/** Seconds left on a running scan: the past scans' pace at first, its own pace as it goes. */
export function remaining(videoS: number, elapsed: number, percent: number, rate: number): number {
  const expected = Math.max(0, rate * videoS - elapsed);
  if (percent < 5 || elapsed < 20) return expected;
  const own = (elapsed * (100 - percent)) / percent, w = Math.min(1, percent / 60);
  return Math.max(0, w * own + (1 - w) * expected);
}

/** The last meaningful line of a scan log (why it failed). */
export function lastError(log: string): string {
  let lines: string[];
  try {
    lines = fs.readFileSync(log, "utf8").split(/\r?\n/).map((x) => x.trim()).filter(Boolean);
  } catch {
    return "";
  }
  for (const x of [...lines].reverse()) if (x.includes("Error") || x.includes("error")) return Array.from(x).slice(0, 300).join("");
  return lines.length ? Array.from(lines[lines.length - 1]).slice(0, 300).join("") : "";
}

/** The latest MP4s in the recordings folder, newest first. */
export function recordings(folder: string, n = 8): any[] {
  return mp4s(folder).slice(0, n).map((f) => fileInfo(f));
}
function mp4s(folder: string): string[] {
  try {
    return fs.readdirSync(folder).filter((f) => f.toLowerCase().endsWith(".mp4")).map((f) => path.join(folder, f))
      .filter(fileExists).sort((a, b) => fs.statSync(b).mtimeMs - fs.statSync(a).mtimeMs);
  } catch {
    return [];
  }
}
function fileInfo(f: string) {
  const st = fs.statSync(f);
  return { name: path.basename(f), size_gb: pyRound(st.size / 1e9, 2), saved: isoLocal(st.mtime, "minutes") };
}

// ---- the service -------------------------------------------------------------------------------------

export class AppService {
  settings: Record<string, any>;
  readonly log: string[] = [];
  info: Record<string, any> = {};
  scans: Job[] = [];
  waiting: string[] = [];
  private scanNow = false;
  private scheduler: Promise<void> | null = null;
  private reanalysing = false;
  lastCall: any = null;
  unread = 0;
  private notified = new Set<string>();
  private held: any[] = [];

  constructor(
    readonly ctx: coach.Ctx & { scansDir: string; logDir: string },
    readonly hooks: Hooks,
    readonly version = "",
  ) {
    this.settings = loadSettings(ctx.settings);
  }

  get scansDir() {
    return this.ctx.scansDir;
  }
  get folder() {
    return path.resolve(this.settings.replays || VIDEOS());
  }

  // ---- settings ----------------------------------------------------------------------------------

  saveSettings(next: Record<string, any>): Record<string, any> {
    const before = { ...this.settings };
    const cleaned = cleanSettings(next, this.settings);
    this.checkSnapshotFolder(cleaned.snapshot_folder, before.snapshot_folder);
    cleaned.phone = false; // no phone access in the Overwolf app
    this.settings = cleaned;
    writeSettings(this.settings, this.ctx.settings);
    const out = { ...this.settings };
    if (JSON.stringify(before.hotkeys) !== JSON.stringify(out.hotkeys) || before.numpad_calls !== out.numpad_calls || before.scoreboard_key !== out.scoreboard_key || before.overlay !== out.overlay || before.overlay_auto !== out.overlay_auto) this.hooks.rebindHotkeys(); // (the key goes to the in-game playbook only when it's on)
    if (out.snapshot_folder && out.snapshot_folder !== before.snapshot_folder) setTimeout(() => this.safely("snapshot", () => this.hooks.snapshot(true)), 0);
    return out;
  }

  /** A new snapshot folder must be there already, except the app's own suggestion in My Drive. */
  private checkSnapshotFolder(folder: string | null, before: string | null): void {
    if (!folder || folder === before || isDir(folder)) return;
    const sug = snapshot.suggestedFolder();
    if (sug && path.resolve(folder) === path.resolve(sug) && isDir(path.dirname(sug))) {
      fs.mkdirSync(sug, { recursive: true });
      return;
    }
    throw new UserError(`${folder} isn't there. In File Explorer, open the team folder (Google Drive, My Drive, then the shared folder: add a shortcut to it in My Drive first) and copy the path from the address bar.`);
  }

  // ---- the log ----------------------------------------------------------------------------------------

  say(line: string): void {
    this.log.push(`${hhmmss()} ${line}`);
    if (this.log.length > 200) this.log.shift();
    try {
      fs.mkdirSync(this.ctx.logDir, { recursive: true });
      const f = path.join(this.ctx.logDir, "recorder.log");
      if (fileExists(f) && fs.statSync(f).size > LOG_MAX) fs.renameSync(f, path.join(this.ctx.logDir, "recorder.1.log"));
      const d = new Date();
      const stamp = `${isoLocal(d, "seconds").replace("T", " ")}`;
      fs.appendFileSync(f, `${stamp} ${line}\n`, "utf8");
    } catch {
      /* logging is best effort */
    }
  }

  private safely(what: string, fn: () => any): any {
    try {
      return fn();
    } catch (e) {
      this.say(`${what}: ${(e as Error)?.message ?? e}`);
      return null;
    }
  }

  // ---- status -------------------------------------------------------------------------------------------

  status(): any {
    const r = this.hooks.recorder();
    const info: any = {
      mode: "match", in_match: Boolean(r?.in_match), recorder: "overwolf",
      ...(r?.in_match && r.started ? { started: r.started } : {}), last_saved: this.info.last_saved ?? null,
    };
    const state = r?.siege ? "recording" : "waiting";
    if (state === "recording" && info.started) info.elapsed_s = Math.trunc((Date.now() - new Date(info.started).getTime()) / 1000);
    const scans = [
      ...this.scans.map((j) => ({ video: path.basename(j.video), started: j.started, done: !j.running, ok: j.running || Boolean(j.ok) })),
      ...this.waiting.map((v) => ({ video: path.basename(v), started: null, done: false, ok: true, queued: true })),
    ];
    return {
      recorder: { state, ...info }, game_running: this.hooks.gameRunning(), disk_free_gb: diskFreeGb(this.folder),
      recordings: recordings(this.folder), scans: scans.slice(-5), log: this.log.slice(-12), settings: { ...this.settings },
      time: Date.now() / 1000, voice: false, shell: true, edition: "overwolf", messages_unread: this.unread,
    };
  }

  // ---- recordings from Overwolf's recorder -----------------------------------------------------------

  /** A recording Overwolf's recorder saved: made seekable (remux), its match's record read from the
   * game events, and scanned. Only an .mp4 in the recordings folder is taken. */
  async recordingNew(video: string): Promise<{ queued: boolean }> {
    const p = path.resolve(video);
    const root = this.folder;
    if (path.extname(p).toLowerCase() !== ".mp4" || !fileExists(p) || !isInside(p, root)) throw new UserError("not a recording in the recordings folder");
    this.safely("game events", () => this.hooks.importMatches("recording saved"));
    this.info = { ...this.info, last_saved: { name: path.basename(p), at: nowIso() } };
    const queued = Boolean(this.settings.auto_scan);
    await remux(p, (l) => this.say(l));
    if (queued) this.queueScan(p);
    this.hooks.changed();
    return { queued };
  }

  /** Overwolf recordings still fragmented (the app closed before the rewrite): made ordinary, so
   * the player can seek them. Files written in the last quietS seconds are left alone. */
  async fixRecordings(quietS = 120): Promise<number> {
    const root = this.folder;
    let n = 0;
    for (const f of [...mp4s(root), ...mp4s(path.join(root, "Overwolf"))].sort()) {
      try {
        if (Date.now() - fs.statSync(f).mtimeMs < quietS * 1000 || !isFragmented(f)) continue;
      } catch {
        continue;
      }
      if (await remux(f, (l) => this.say(l))) n++;
    }
    return n;
  }

  /** Parts a scan reads at once: a quarter of the CPU's threads, 2 to 6; only 2 while Siege runs
   * (a scan allowed during games stays light). service.scan_jobs */
  scanJobs(): number {
    if (this.hooks.gameRunning()) return 2;
    return Math.max(2, Math.min(6, Math.floor((require("os").cpus().length || 8) / 4)));
  }

  // ---- the scan queue ------------------------------------------------------------------------------------

  queueScan(video: string): void {
    this.waiting.push(video);
    this.say(`scan queued: ${path.basename(video)}`);
    if (!this.scheduler) this.scheduler = this.runScans().finally(() => (this.scheduler = null));
  }

  private busy(): boolean {
    return this.scans.some((j) => j.running);
  }

  private async runScans(): Promise<void> {
    for (;;) {
      if (!this.waiting.length) return;
      const busy = this.busy();
      if (busy || (!this.settings.scan_while_playing && !this.scanNow && this.hooks.gameRunning())) {
        await sleep(busy ? 2000 : SCAN_POLL_S * 1000);
        continue;
      }
      const video = this.waiting.shift()!;
      if (!this.waiting.length) this.scanNow = false; // "scan now" covers the queue it started
      await this.scan(video);
    }
  }

  /** Starts one scan; resolves once it's started (its end is handled by itself). */
  async scan(video: string): Promise<Job> {
    const out = path.join(this.scansDir, stemOf(video));
    fs.mkdirSync(this.scansDir, { recursive: true });
    const logFile = out + "_scan.log";
    fs.writeFileSync(logFile, "", "utf8");
    const write = (line: string) => {
      try {
        fs.appendFileSync(logFile, line + "\n", "utf8");
      } catch {
        /* best effort */
      }
    };
    const job: Job = { video, out, started: nowIso(), progress: out + "_progress.json", task: null, running: true, jobs: this.scanJobs() };
    this.scans.push(job);
    if (this.scans.length > 20) this.scans = this.scans.filter((j) => j.running).concat(this.scans.filter((j) => !j.running).slice(-10));
    this.say(`scanning ${path.basename(video)}`);
    const t0 = Date.now();
    let failed: any = null;
    try {
      job.task = this.hooks.runScan(video, out, job.progress, write, job.jobs);
      await job.task.done;
    } catch (e) {
      failed = e;
    }
    job.running = false;
    if (job.cancelled) this.say(`scan cancelled: ${path.basename(video)}`);
    else if (job.stopped) this.say(`scan stopped: ${path.basename(video)} (it runs again next time the app starts)`);
    else if (!failed) {
      job.ok = true;
      const videoS = mp4Duration(video);
      if (videoS > 60) writeQuiet(out + "_timing.json", JSON.stringify({ video_s: Math.round(videoS * 10) / 10, scan_s: Math.round((Date.now() - t0) / 100) / 10, jobs: job.jobs, at: Date.now() / 1000 }));
      const renamed = this.renameScanned(video);
      const n = this.syncHistory(renamed ? stemOf(renamed) : path.basename(out));
      this.say(`scan done: ${path.basename(renamed || video)}` + (n ? ` (added to your matches: ${n})` : ""));
      this.safely("re-scoring", () => this.reanalyse());
      this.safely("snapshot", () => this.hooks.snapshot(false));
    } else {
      const why = (failed?.message || String(failed)).split("\n")[0];
      write(`Error: ${why}`);
      writeQuiet(out + "_scan.failed", `${why}\n`);
      this.say(`scan failed: ${path.basename(video)} (see ${path.basename(out)}_scan.log)`);
    }
    this.hooks.changed();
    return job;
  }

  /** Every recording in the recordings folder with its scan status, newest first. */
  scanList(): any {
    const files = mp4s(this.folder);
    const running = new Map(this.scans.filter((j) => j.running).map((j) => [real(j.video), j]));
    const waiting = this.waiting.map(real);
    const byVideo = new Map<string, number[]>();
    for (const m of history.matches(this.ctx.db)) if (m.video) (byVideo.get(real(m.video)) || byVideo.set(real(m.video), []).get(real(m.video))!).push(m.id);
    const playing = this.hooks.gameRunning();
    const held = playing && !this.settings.scan_while_playing && !this.scanNow;
    const jobs = this.scanJobs(), rate = scanRate(this.scansDir, 5, jobs);
    let ahead = 0;
    const etas = new Map<string, number>();
    for (const [key, j] of running) {
      const p = overall(j.progress) || { percent: 0 };
      const el = (Date.now() - new Date(j.started).getTime()) / 1000;
      etas.set(key, remaining(mp4Duration(j.video), el, p.percent || 0, rate));
      ahead += etas.get(key)!;
    }
    for (const key of waiting) {
      etas.set(key, ahead + rate * mp4Duration(key));
      ahead = etas.get(key)!;
    }
    const out = files.map((f) => {
      const key = real(f), pre = path.join(this.scansDir, stemOf(f));
      const item: any = { ...fileInfo(f), matches: byVideo.get(key) || [] };
      if (running.has(key)) {
        item.status = "scanning";
        item.progress = overall(running.get(key)!.progress) || { stage: "starting", percent: 0 };
        item.eta_s = pyRound(etas.get(key) || 0);
      } else if (waiting.includes(key)) {
        item.status = "queued";
        item.place = waiting.indexOf(key) + 1;
        item.eta_s = pyRound(etas.get(key) || 0);
      } else if (fileExists(pre + "_fights.csv") || fileExists(pre + "_m1_fights.csv")) item.status = "scanned";
      else if (fileExists(pre + "_scan.failed")) {
        item.status = "failed";
        item.why = lastError(pre + "_scan.log");
      } else item.status = "not scanned";
      return item;
    });
    return { recordings: out, siege_open: playing, held, auto_scan: Boolean(this.settings.auto_scan), queue_s: pyRound(ahead), rate: pyRound(rate, 3), jobs };
  }

  /** A recording in the recordings folder by file name (nothing outside it). */
  private replay(name: string): string | null {
    const folder = this.folder, f = path.resolve(folder, path.basename(String(name)));
    return path.dirname(f) === folder && path.extname(f).toLowerCase() === ".mp4" && fileExists(f) ? f : null;
  }

  private busyVideos(): Set<string> {
    return new Set([...this.scans.filter((j) => j.running).map((j) => real(j.video)), ...this.waiting.map(real)]);
  }

  /** Queue the chosen recordings (a scanned or failed one is scanned again). */
  queueNames(names: string[]): number {
    const busy = this.busyVideos();
    let n = 0;
    for (const name of names) {
      const f = this.replay(name);
      if (!f || busy.has(real(f))) continue;
      const pre = path.join(this.scansDir, stemOf(f));
      fs.rmSync(pre + "_scan.failed", { force: true });
      fs.rmSync(pre + "_scan.skip", { force: true });
      this.queueScan(f);
      busy.add(real(f));
      n++;
    }
    return n;
  }

  /** Take a recording off the queue, or stop its scan if it's running. */
  cancelScan(name: string): boolean {
    const f = this.replay(name);
    if (!f) return false;
    const skip = path.join(this.scansDir, stemOf(f)) + "_scan.skip";
    fs.mkdirSync(this.scansDir, { recursive: true });
    fs.writeFileSync(skip, "cancelled in the app\n", "utf8");
    const before = this.waiting.length;
    this.waiting = this.waiting.filter((v) => real(v) !== real(f));
    if (this.waiting.length !== before) {
      this.say(`scan cancelled: ${path.basename(f)}`);
      return true;
    }
    const job = this.scans.find((j) => j.running && real(j.video) === real(f));
    if (!job) {
      fs.rmSync(skip, { force: true }); // nothing was cancelled
      return false;
    }
    job.stopped = job.cancelled = true;
    job.task?.cancel();
    return true;
  }

  /** After its scan: name a recording, and its scan files, by when and where it was played
   * ("2026-11-27_22-31 Outback.mp4"; two matches: "... Bank + Clubhouse"). Only recordings in the
   * recordings folder; the new path, or null when it stays as it is. */
  renameScanned(video: string): string | null {
    const folder = this.folder;
    if (!fileExists(video) || path.dirname(real(video)) !== real(folder) || /^\d{4}-\d{2}-\d{2}_\d{2}-\d{2} /.test(stemOf(video))) return null;
    const old = stemOf(video), ext = path.extname(video);
    const files = safeList(this.scansDir);
    let metas = files.filter((f) => f.startsWith(old + "_m") && /^_m.*_meta\.json$/.test(f.slice(old.length))).sort().map((f) => path.join(this.scansDir, f));
    if (!metas.length) metas = [path.join(this.scansDir, old + "_meta.json")];
    let maps = [...new Set(metas.filter(fileExists).map((m) => mapTitle(json(m).map)))];
    if (!maps.length) maps = ["Unknown map"];
    const at = playedAt({ prefix: path.join(this.scansDir, old), video } as any);
    const p2 = (n: number) => String(n).padStart(2, "0");
    let base = `${at.getFullYear()}-${p2(at.getMonth() + 1)}-${p2(at.getDate())}_${p2(at.getHours())}-${p2(at.getMinutes())} ` + maps.join(" + ");
    base = base.replace(/[<>:"/\\|?*]/g, "");
    let name = base, k = 2;
    while (fs.existsSync(path.join(folder, name + ext)) || files.some((f) => f.startsWith(name + "_"))) name = `${base} (${k++})`;
    const dest = path.join(folder, name + ext);
    try {
      fs.renameSync(video, dest);
    } catch (e: any) {
      this.say(`couldn't rename ${path.basename(video)}: ${e?.code || e?.message || e}`);
      return null;
    }
    for (const f of files.filter((f) => f.startsWith(old + "_")).sort()) {
      try {
        fs.renameSync(path.join(this.scansDir, f), path.join(this.scansDir, name + f.slice(old.length)));
      } catch {
        /* in use: keep it */
      }
    }
    for (const f of safeList(this.scansDir).filter((f) => f.startsWith(name) && f.endsWith("_meta.json"))) {
      const m = path.join(this.scansDir, f), d = json(m);
      if (d.video) {
        d.video = dest;
        fs.writeFileSync(m, JSON.stringify(d, null, 1).replace(/\n/g, "\r\n"), "utf8");
      }
    }
    if (fs.existsSync(this.ctx.db)) history.forget(this.ctx.db, path.join(this.scansDir, old));
    this.say(`renamed ${path.basename(video)} -> ${path.basename(dest)}`);
    return dest;
  }

  /** Delete the scans of recordings in the recordings folder (and the recordings, when withVideo).
   * Recordings being scanned or waiting are left alone. */
  deleteScans(names: string[], withVideo = false): any {
    const busy = this.busyVideos();
    const done = { scans: 0, videos: 0, skipped: [] as string[] };
    for (const name of names) {
      const f = this.replay(name);
      if (!f) continue;
      if (busy.has(real(f))) {
        done.skipped.push(path.basename(f));
        continue;
      }
      const stem = stemOf(f), pre = path.join(this.scansDir, stem);
      for (const g of safeList(this.scansDir).filter((g) => g.startsWith(stem + "_"))) fs.rmSync(path.join(this.scansDir, g), { force: true });
      if (fs.existsSync(this.ctx.db)) history.forget(this.ctx.db, pre);
      done.scans++;
      if (withVideo) {
        try {
          fs.rmSync(f);
          done.videos++;
        } catch (e: any) {
          done.skipped.push(`${path.basename(f)} (${e?.code || e?.message || e})`);
        }
      } else {
        fs.mkdirSync(this.scansDir, { recursive: true });
        fs.writeFileSync(pre + "_scan.skip", "scan deleted in the app\n", "utf8");
      }
    }
    const s = (n: number) => (n !== 1 ? "s" : "");
    this.say(`deleted ${done.scans} scan${s(done.scans)}` + (done.videos ? ` and ${done.videos} recording${s(done.videos)}` : ""));
    return done;
  }

  /** Stop running scans and forget queued ones. A stopped scan isn't marked failed: it's queued again
   * the next time the app starts. */
  stopScans(): number {
    this.waiting = [];
    const running = this.scans.filter((j) => j.running);
    for (const j of running) {
      j.stopped = true;
      j.task?.cancel();
    }
    return running.length;
  }

  /** Recordings in the recordings folder with no finished scan (and no failed or skipped one). */
  unscanned(): string[] {
    return mp4s(this.folder).reverse().filter((f) => {
      const pre = path.join(this.scansDir, stemOf(f));
      const done = fileExists(pre + "_fights.csv") || fileExists(pre + "_m1_fights.csv");
      const skipped = fileExists(pre + "_scan.failed") || fileExists(pre + "_scan.skip");
      return !done && !skipped;
    });
  }

  /** The Start / stop scans hotkey: "stopped", "started" or "none". */
  scanToggle(): string {
    if (this.busy() || this.waiting.length) {
      const n = this.stopScans();
      this.scanNow = false;
      this.say(`scans stopped by hotkey (${n} running)`);
      return "stopped";
    }
    const todo = this.unscanned();
    if (!todo.length) return "none";
    this.scanNow = true;
    for (const v of todo) this.queueScan(v);
    return "started";
  }

  /** Queue the recordings whose scan never finished (stopped when the app closed, say). */
  resumeScans(): number {
    if (!this.settings.auto_scan) return 0;
    const busy = new Set([...this.scans.filter((j) => j.running).map((j) => j.video), ...this.waiting]);
    const todo = this.unscanned().filter((v) => !busy.has(v));
    for (const v of todo) this.queueScan(v);
    return todo.length;
  }

  // ---- the history ------------------------------------------------------------------------------------------

  /** Add scans the history doesn't have yet (or that changed). only: a scan's name (its _m1, _m2
   * parts included). Returns how many were added. */
  syncHistory(only: string | null = null): number {
    if (!isDir(this.scansDir)) return 0;
    let n = 0;
    for (const prefix of history.analysed([this.scansDir])) {
      const name = path.basename(prefix);
      if (only && !(name === only || name.startsWith(only + "_m"))) continue;
      if (history.stale(this.ctx.db, prefix)) {
        history.ingest(this.ctx.db, prefix, readCsv);
        n++;
      }
    }
    return n;
  }

  /** Re-score each scanned match that's out of date: its match record has round intel the scan
   * hasn't been corrected by yet, or it was scored by an older report version. From the scan's
   * frames, so it takes seconds; skips recordings being scanned. Returns how many. */
  reanalyse(): number {
    if (this.reanalysing) return 0;
    this.reanalysing = true;
    try {
      const rows = history.matches(this.ctx.db);
      const [linked] = links(rows, stored(this.ctx.replayStore), this.ctx.replayStore);
      const busy = this.busyVideos(), maps = new Set(availableMaps());
      let done = 0;
      for (const m of rows) {
        let r = linked.get(m.id);
        r = r && r.intel ? r : null;
        const prefix = m.prefix, meta = json(prefix + "_meta.json");
        if (!fileExists(prefix + "_frames.csv")) continue;
        if ((r === null || meta.replay === replayRef(r)) && meta.report_v === REPORT_V) continue;
        if (m.video && busy.has(real(m.video))) continue;
        try {
          rescore(prefix, this.ctx.db, { map: maps.has(meta.map) ? meta.map : null, replay: r });
        } catch (e) {
          this.say(`re-scoring ${path.basename(prefix)}: ${(e as Error).message}`);
          continue;
        }
        const fixes = json(prefix + "_meta.json").replay_fixes || [];
        this.say(`${path.basename(prefix)}: re-scored` + (r === null ? "" : `, ${fixes.length} correction${fixes.length !== 1 ? "s" : ""} from the match report`));
        done++;
      }
      return done;
    } finally {
      this.reanalysing = false;
    }
  }

  // ---- the play caller ------------------------------------------------------------------------------------

  callerSlots(): any {
    return coach.callerSlots(this.ctx);
  }

  callerView(): any {
    let last = this.lastCall;
    if (last && Date.now() / 1000 - last.t > UNDO_S) last = null;
    return {
      side: this.settings.caller_side || "attack", slots: this.callerSlots(), last, numpad: this.settings.numpad_calls || "game",
      sound: Boolean(this.settings.call_sound), game: this.hooks.gameRunning(), keys: this.hooks.hotkeyStatus(),
    };
  }

  /** Call a play by its slot (Numpad n, for the caller's side) or by id. */
  callerCall(n: number | null, playId: string | null = null, source = "hotkey"): any {
    const side = this.settings.caller_side || "attack";
    let play: any;
    if (playId === null || playId === undefined) {
      const slots = this.callerSlots()[side];
      if (!n || n > slots.length) throw new UserError(`no play in slot ${n} for ${side}: star plays in the Playbook to fill the slots`);
      play = slots[n - 1];
    } else {
      play = (Object.values(this.callerSlots()) as any[][]).flat().find((p) => p.id === playId) || { id: playId, name: playId };
    }
    const c = coach.playCall(this.ctx, { play_id: play.id, side, map: play.map || "", site: play.site || "" }, source);
    this.lastCall = { id: c.id, play: play.name, play_id: play.id, t: c.t, side, source };
    this.say(`play called (${source}): ${play.name}`);
    this.hooks.changed();
    return this.lastCall;
  }

  /** Take back the last call, if it's recent (a key pressed by mistake). */
  callerUndo(): any {
    const last = this.lastCall;
    if (!last || Date.now() / 1000 - last.t > UNDO_S) return null;
    playbook.uncall(last.id, coach.playCalls(this.ctx));
    this.lastCall = null;
    this.say(`call taken back: ${last.play}`);
    this.hooks.changed();
    return last;
  }

  /** Set the caller's side; null switches it. */
  callerSide(side: string | null = null): string {
    const cur = this.settings.caller_side || "attack";
    const next = side === "attack" || side === "defense" ? side : cur === "attack" ? "defense" : "attack";
    this.saveSettings({ caller_side: next });
    this.hooks.changed();
    return next;
  }

  hotkeysView(): any {
    const st = this.hooks.hotkeyStatus(), b = this.settings.hotkeys || {};
    return {
      actions: Object.entries(ACTIONS).map(([k, [label, d]]) => ({ name: k, label, combo: b[k] ?? "", default: d, status: b[k] ? st[k] ?? null : "off" })),
      numpad: this.settings.numpad_calls || "game", numpad_keys: NUMPAD, numpad_held: st.numpad === "held", sound: Boolean(this.settings.call_sound),
      volume: Number.parseInt(String(this.settings.sound_volume ?? 35), 10), running: true, slots: this.callerSlots(),
    };
  }

  numpadWanted(): boolean {
    const mode = this.settings.numpad_calls || "game";
    return mode === "always" || (mode === "game" && this.hooks.gameRunning());
  }

  /** The match hotkey: "start", "end" or why it can't ("off"). */
  markMatch(what = "toggle"): string {
    const r = this.hooks.recorder();
    if (!r?.siege) return "off";
    if (what === "toggle") what = r.in_match ? "end" : "start";
    if (what !== "start" && what !== "end") return "off";
    this.hooks.record(what);
    this.say("you marked the match " + (what === "start" ? "start" : "over: saving it"));
    return what;
  }

  /** The record hotkey: "on" (started) or "off" (stopped). */
  recordToggle(): string {
    const r = this.hooks.recorder();
    if (r?.in_match) {
      this.hooks.record("end");
      return "off";
    }
    this.hooks.record("start");
    return "on";
  }

  // ---- a bug report ----------------------------------------------------------------------------------------

  /** A zip for a bug report: the logs, the version, settings without paths, the graphics card
   * check and the recorder's state. No video, no voice, no match data. */
  diagnostics(dest: string, extra: Record<string, any> = {}): string {
    const home = require("os").homedir() as string;
    const scrub = (t: string) => t.split(home).join("%USERPROFILE%").split(home.split(path.sep).join("/")).join("%USERPROFILE%")
      .replace(/(token|key|secret)(["'=: ]+)[A-Za-z0-9_\-]{12,}/gi, "$1$2<removed>");
    fs.mkdirSync(dest, { recursive: true });
    const d = new Date(), p2 = (n: number) => String(n).padStart(2, "0");
    const out = path.join(dest, `R6 Playbook diagnostics ${d.getFullYear()}-${p2(d.getMonth() + 1)}-${p2(d.getDate())} ${p2(d.getHours())}-${p2(d.getMinutes())}.zip`);
    const settings = Object.fromEntries(Object.entries(this.settings).map(([k, v]) => [k, typeof v === "string" && (v.includes(":\\") || v.startsWith("\\\\")) ? "<path>" : v]));
    const info = { version: this.version, windows: `${require("os").version()} ${require("os").release()}`, recorder: this.hooks.recorder(), settings, game_running: this.hooks.gameRunning(), made: nowIso(), ...extra };
    const entries: [string, string][] = [["info.json", scrub(JSON.stringify(info, null, 1))], ["recent.log", scrub(this.log.join(String.fromCharCode(10)))]];
    for (const f of ["shell.log", "shell.log.1", "recorder.log", "recorder.1.log"].map((n) => path.join(this.ctx.logDir, n)).concat([path.join(this.ctx.playbookDir, "gpu.json")])) {
      try {
        if (!fileExists(f)) continue;
        const b = fs.readFileSync(f);
        entries.push([path.basename(f), scrub(b.subarray(Math.max(0, b.length - 3_000_000)).toString("utf8"))]);
      } catch {
        /* skip it */
      }
    }
    writeZip(out, entries);
    return out;
  }

  // ---- team messages ---------------------------------------------------------------------------------------

  /** Count unread messages and notify new ones: never while Siege is running (they're held, then
   * summed up in one notification once it closes). notify false: counted, not notified (what was
   * there at start). Returns the unread count. */
  checkMessages(notify = true): number {
    const ctx = coach.teamCtx(this.ctx);
    let n = 0, fresh: any[] = [];
    if (ctx.on) {
      const unread = messages.unread(messages.visible(ctx.folder, ctx.team, ctx.me), messages.readIds(messagesRead(this.ctx)), ctx.me);
      n = unread.length;
      fresh = unread.filter((m: any) => !this.notified.has(m.id));
      for (const m of fresh) this.notified.add(m.id);
    }
    const changed = n !== this.unread;
    this.unread = n;
    if (notify && fresh.length && this.settings.notify_messages !== false) this.held.push(...fresh);
    if (this.held.length && !this.hooks.gameRunning()) {
      const held = this.held;
      this.held = [];
      const [title, text] = messageNote(held);
      this.safely("notification", () => this.hooks.notify(title, text));
    }
    if (changed) this.hooks.changed();
    return n;
  }

  // ---- the team folder ---------------------------------------------------------------------------------------

  /** A new team folder in that cloud folder, with you on its roster, made this app's team folder. */
  teamfolderCreate(cloud: string, name: string | null): string {
    const c = snapshot.clouds().find((x) => x.id === cloud);
    if (!c) throw new UserError("that cloud folder isn't on this PC");
    const nm = safeName(name);
    const folder = path.join(c.root, nm);
    if (snapshot.isTeamFolder(folder)) throw new UserError(`${nm} is already a team folder: join it instead`);
    fs.mkdirSync(folder, { recursive: true });
    const me = team.meOf(stored(this.ctx.replayStore));
    const members = me ? [{ profile_id: me.profile_id, name: me.name || "?", main: true }] : [];
    team.saveTeam(folder, { name: nm, members, igl: me ? me.profile_id : null }, me ? me.profile_id : null);
    this.saveSettings({ snapshot_folder: folder });
    this.say(`team folder made: ${folder}`);
    return folder;
  }

  /** Join a team folder found on this PC (or any folder with a team roster in it). */
  teamfolderUse(p: string): void {
    if (!snapshot.isTeamFolder(p)) throw new UserError("that folder has no team roster in it: ask your IGL to share the team folder");
    this.saveSettings({ snapshot_folder: p });
    this.say(`joined the team folder: ${p}`);
  }
}

/** A Windows notification for new messages: [title, text]. */
export function messageNote(msgs: any[]): [string, string] {
  const what: Record<string, string> = { plan: "sent a play", guide: "sent a guide", link: "sent a link" };
  if (msgs.length === 1) {
    const m = msgs[0];
    const body = m.text || m.play?.name || m.source?.title || m.title || m.url || "";
    return [`${m.by || "A teammate"} ${what[m.kind] || "sent a message"}`, Array.from(String(body)).slice(0, 200).join("")];
  }
  const who = [...new Set(msgs.map((m) => m.by || "?"))];
  return [`${msgs.length} new team messages`, "From " + who.slice(0, 4).join(", ") + (who.length > 4 ? "…" : "")];
}

// ---- small helpers -------------------------------------------------------------------------------------------

export const DEFAULT_TEAM_NAME = "R6 Playbook Team";
/** teamfolder.safe_name */
export function safeName(name: string | null | undefined): string {
  const n = String(name || "").trim().replace(/[<>:"/\\|?*\x00-\x1f]/g, "").replace(/^[. ]+|[. ]+$/g, "");
  return Array.from(n).slice(0, 60).join("") || DEFAULT_TEAM_NAME;
}

const sleep = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));
function isDir(p: string): boolean {
  try {
    return fs.statSync(p).isDirectory();
  } catch {
    return false;
  }
}
function isInside(p: string, root: string): boolean {
  const rel = path.relative(real(root), real(p));
  return Boolean(rel) && !rel.startsWith("..") && !path.isAbsolute(rel);
}
function safeList(dir: string): string[] {
  try {
    return fs.readdirSync(dir);
  } catch {
    return [];
  }
}
function writeQuiet(file: string, text: string): void {
  try {
    fs.writeFileSync(file + ".tmp", text, "utf8");
    fs.renameSync(file + ".tmp", file);
  } catch {
    /* a nicety */
  }
}
function diskFreeGb(folder: string): number {
  let p = folder;
  while (!isDir(p) && path.dirname(p) !== p) p = path.dirname(p);
  try {
    const s = fs.statfsSync(p);
    return pyRound((s.bavail * s.bsize) / 1e9, 1);
  } catch {
    return 0;
  }
}
export { exists };
