/**
 * The match recorder on Overwolf's recorder package (OBS game capture), phase 3 of
 * docs/plan_ow_electron.md. Started and stopped by Siege's game events (gep.ts):
 *
 *   phase "loading" (or match_start)  start: the ban phase and the first round are in the file
 *   match_end                         stop END_PAD_MS later
 *   Siege closed                      stop
 *   no match_start within NO_MATCH_MS after "loading" (a dodge, a crash): stop and delete
 *
 * Audio tracks, as the Python recorder writes them (r6playbook.audio): 1 the mix, 2 Siege's own
 * sound (game, in-game voice, announcer), 3 the microphone, 4 Discord.
 *
 * Files go to <recordings folder>/R6Playbook_<date>.mp4 (renamed by when and where the match was
 * played once it's scanned), each with notes in <data>/recordings/<name>.json: when it started and
 * the game event log it belongs to.
 */
import { screen } from "electron";
import * as fs from "fs";
import * as path from "path";
import type { GameEventLog } from "./gep";

export const SIEGE = 10826;
const T1 = 1, T2 = 2, T3 = 4, T4 = 8; // AudioTracks bitmask
const END_PAD_MS = 5_000;
const NO_MATCH_MS = 5 * 60_000;

type Log = (line: string) => void;
type State = "idle" | "starting" | "recording" | "stopping";

export interface RecorderSettings {
  folder: string; // the player's recordings folder (Settings > General)
  fps: number;
  mic?: string | null; // a microphone's name (Settings > Audio); empty: Windows' default
  monitor?: number | null; // 1 = main, then left to right (as the app numbers them); empty: main
}

/** The player's monitor number -> an Electron display: 1 = the main one, then left to right
 * (r6playbook numbers them this way in Settings). */
export function displayFor(monitor: number | null | undefined): Electron.Display {
  const main = screen.getPrimaryDisplay();
  const rest = screen.getAllDisplays().filter((d) => d.id !== main.id).sort((a, b) => a.bounds.x - b.bounds.x);
  const all = [main, ...rest];
  return (monitor && all[monitor - 1]) || main;
}

function stamp(d = new Date()): string {
  const p = (n: number) => String(n).padStart(2, "0");
  return `${p(d.getMonth() + 1)}-${p(d.getDate())}-${d.getFullYear()}_${p(d.getHours())}-${p(d.getMinutes())}-${p(d.getSeconds())}`;
}

export class MatchRecorder {
  private rec: any = null;
  private state: State = "idle";
  private file: string | null = null;
  private gepFile: string | null = null; // the event log at the start (it closes with Siege)
  private matchStarted = false;
  private noMatchTimer: NodeJS.Timeout | null = null;
  private stopTimer: NodeJS.Timeout | null = null;
  private siege: { pid?: number; exe: string } = { exe: "RainbowSix.exe" };
  private lastStats: any = null;
  private warnings: string[] = [];
  private siegeRunning = false;
  private startedAt: string | null = null;
  /** Called with the recorder's state whenever it changes (the page shows it). */
  onState: (s: { siege: boolean; in_match: boolean; started: string | null; why: string }) => void = () => {};

  constructor(
    private events: GameEventLog,
    private settings: () => Promise<RecorderSettings>,
    private log: Log,
    private onSaved: (video: string) => Promise<boolean> = async () => false,
    private metaDir: string = "", // each recording's notes (<data>/recordings/<name>.json)
  ) {
    events.on("phase", (p: string) => {
      if (p === "loading") void this.start("loading");
    });
    events.on("match-start", () => {
      this.matchStarted = true;
      this.clearNoMatch();
      if (this.state === "idle") void this.start("match_start");
    });
    events.on("match-end", () => {
      if (this.state !== "recording" && this.state !== "starting") return;
      if (this.stopTimer) clearTimeout(this.stopTimer);
      this.stopTimer = setTimeout(() => void this.stop("match_end"), END_PAD_MS);
    });
    events.on("exit", () => {
      this.siegeRunning = false;
      void this.stop("siege closed");
      this.report("siege closed");
    });
  }

  /** Siege is running (as the game events say). */
  get siegeOpen(): boolean {
    return this.siegeRunning;
  }

  /** The microphones Overwolf's recorder can capture (Settings > Audio), by name. */
  async microphones(): Promise<{ id: string; name: string }[]> {
    try {
      const info = await this.rec?.queryInformation();
      return (info?.audio?.inputDevices || []).map((d: any) => ({ id: String(d.id), name: String(d.name) }));
    } catch {
      return [];
    }
  }

  /** The state for the page: Siege running, a match being recorded, since when. */
  report(why = ""): void {
    const recording = this.state === "recording" || this.state === "starting";
    this.onState({ siege: this.siegeRunning, in_match: recording, started: recording ? this.startedAt : null, why });
  }

  /** The player's own keys and buttons: "start" (record now, a match), "end" (save it now),
   * "toggle". A recording started this way is never deleted as "no match". */
  async manual(what: string): Promise<void> {
    const busy = this.state === "recording" || this.state === "starting";
    if (what === "toggle") what = busy ? "end" : "start";
    if (what === "start" && !busy) {
      await this.start("by hand");
      this.matchStarted = true;
      this.clearNoMatch();
    } else if (what === "end" && busy) {
      await this.stop("by hand");
    }
  }

  /** The utility package: where Siege's process is (game capture wants it). */
  attachUtility(utility: any): void {
    utility.on("game-launched", (g: any) => {
      if (g?.classId !== SIEGE && g?.id !== SIEGE) return;
      const exe = g.processInfo?.fullPath ? path.basename(g.processInfo.fullPath) : this.siege.exe;
      this.siege = { pid: g.processInfo?.pid, exe };
      this.siegeRunning = true;
      this.log(`recorder: Siege is ${exe} (pid ${this.siege.pid ?? "?"})`);
      this.report("siege running");
    });
    utility.on("game-exit", (g: any) => {
      if (g?.classId !== SIEGE && g?.id !== SIEGE) return;
      this.siegeRunning = false;
      this.report("siege closed");
    });
    void utility.trackGames({ gamesIds: [SIEGE] }).catch((e: Error) => this.log(`recorder: can't track Siege: ${e.message}`));
  }

  attach(rec: any): void {
    if (this.rec) return;
    this.rec = rec;
    rec.on("recording-started", (a: any) => this.log(`recorder: recording ${a?.filePath ?? ""}`));
    rec.on("recording-stopped", (a: any) => this.stopped(a));
    rec.on("stats", (s: any) => (this.lastStats = s));
    rec.on("performance-warning", (w: any) => {
      const line = `${w.type} ${w.percentage}% (${w.skippedFrames} of ${w.totalFrames} frames)`;
      this.warnings.push(line);
      this.log(`recorder: performance warning: ${line}`);
    });
    this.log("recorder: ready");
  }

  private clearNoMatch(): void {
    if (this.noMatchTimer) clearTimeout(this.noMatchTimer);
    this.noMatchTimer = null;
  }

  private async captureSettings(s: RecorderSettings): Promise<any> {
    const b = await this.rec.createSettingsBuilder({ includeDefaultAudioSources: false });
    b.addGameSource({ name: "siege", gameProcess: this.siege.pid ?? this.siege.exe, captureCursor: false, captureOverlays: false });
    b.addApplicationAudioCapture({ processName: this.siege.exe }, { tracks: T1 | T2 });
    // the microphone chosen in Settings > Audio, by its name; Windows' default when none or gone
    const mic = s.mic ? await this.inputDevice(s.mic) : null;
    if (mic) b.addAudioCapture({ id: mic.id, name: mic.name }, { tracks: T1 | T3 });
    else b.addAudioDefaultCapture("input", {}, { tracks: T1 | T3 });
    b.addApplicationAudioCapture({ processName: "Discord.exe" }, { tracks: T1 | T4 });
    // The game's monitor (Settings > General: the one Siege is on) at its full resolution
    const d = displayFor(s.monitor);
    const w = Math.round(d.size.width * d.scaleFactor), h = Math.round(d.size.height * d.scaleFactor);
    const fps = s.fps || 60;
    b.videoSettings.baseWidth = b.videoSettings.outputWidth = w;
    b.videoSettings.baseHeight = b.videoSettings.outputHeight = h;
    b.videoSettings.fps = fps;
    // ~0.1 bit per pixel per frame: 12 Mb/s at 1080p60, 22 Mb/s at 1440p60
    b.videoEncoderSettings.bitrate = Math.max(6000, Math.min(40000, Math.round((w * h * fps * 0.1) / 1000)));
    b.videoEncoderSettings.keyint_sec = 2; // seeking in match review
    return b.build();
  }

  async start(why: string): Promise<void> {
    if (!this.rec || this.state !== "idle") return;
    this.state = "starting";
    this.matchStarted = why === "match_start";
    this.warnings = [];
    this.lastStats = null;
    try {
      const s = await this.settings();
      const folder = s.folder;
      fs.mkdirSync(folder, { recursive: true });
      const base = path.join(folder, `R6Playbook_${stamp()}`);
      const settings = await this.captureSettings(s);
      await this.rec.startRecording(
        { filePath: base, fileFormat: "fragmented_mp4", audioTrack: T1 | T2 | T3 | T4, autoShutdownOnGameExit: true },
        settings,
      );
      this.file = base;
      this.gepFile = this.events.current;
      this.state = "recording";
      this.startedAt = new Date().toISOString();
      this.report(why);
      this.events.note("recording-start", { file: base, why, epoch: Date.now() });
      this.log(`recorder: started (${why}): ${base} ${settings.videoSettings.baseWidth}x${settings.videoSettings.baseHeight}@${settings.videoSettings.fps} ${settings.videoEncoderSettings.type} ${settings.videoEncoderSettings.bitrate} kb/s`);
      if (!this.matchStarted) {
        this.noMatchTimer = setTimeout(() => void this.stop("no match", true), NO_MATCH_MS);
      }
    } catch (e: any) {
      this.state = "idle";
      this.log(`recorder: couldn't start: ${e?.codeStr ?? ""} ${e?.message ?? e}`);
      this.report("couldn't start");
    }
  }

  private discard = false;

  async stop(why: string, discard = false): Promise<void> {
    this.clearNoMatch();
    if (this.stopTimer) clearTimeout(this.stopTimer);
    this.stopTimer = null;
    if (!this.rec || (this.state !== "recording" && this.state !== "starting")) return;
    this.state = "stopping";
    this.discard = discard;
    this.log(`recorder: stopping (${why})`);
    try {
      await this.rec.stopRecording();
    } catch (e: any) {
      this.log(`recorder: stop failed: ${e?.codeStr ?? ""} ${e?.message ?? e}`);
      this.state = "idle";
    }
  }

  private stopped(a: any): void {
    const file: string | undefined = a?.filePath;
    const st = a?.stats ?? this.lastStats;
    const skipped = st ? `${st.outputSkippedFrames}/${st.outputTotalFrames} output, ${st.renderSkippedFrames}/${st.renderTotalFrames} render frames skipped` : "no stats";
    this.log(
      `recorder: stopped: ${file ?? "(no file)"} ${Math.round((a?.duration ?? 0) / 1000)} s` +
        `${a?.hasError ? ` ERROR ${a?.error ?? a?.reason}` : ""}; ${skipped}`,
    );
    this.events.note("recording-stop", { file, duration_ms: a?.duration, start_epoch: a?.startTimeEpoch, error: a?.error, reason: a?.reason });
    if (file && fs.existsSync(file)) {
      if (this.discard) {
        try {
          fs.unlinkSync(file);
          this.log(`recorder: deleted ${file}: no match started`);
        } catch (e) {
          this.log(`recorder: couldn't delete ${file}: ${(e as Error).message}`);
        }
      } else {
        const meta = {
          video: file,
          start_epoch: a?.startTimeEpoch,
          duration_ms: a?.duration,
          game_events: this.gepFile,
          stats: st,
          performance_warnings: this.warnings,
          error: a?.hasError ? (a?.error ?? a?.reason) : null,
        };
        try {
          fs.mkdirSync(this.metaDir, { recursive: true });
          fs.writeFileSync(this.metaFile(file), JSON.stringify(meta, null, 1));
        } catch (e) {
          this.log(`recorder: couldn't write the sidecar: ${(e as Error).message}`);
        }
        if (!a?.hasError || (a?.duration ?? 0) > 0) void this.handOver(file); // the app scans it
      }
    }
    this.state = "idle";
    this.file = null;
    this.discard = false;
    this.startedAt = null;
    this.report("saved");
  }

  /** Give a saved recording to the app (remux, match record, scan); its .json notes when that worked. */
  private async handOver(video: string): Promise<void> {
    if (!(await this.onSaved(video))) return; // tried again on the next start (handOverLeftovers)
    const side = this.metaFile(video);
    try {
      const meta = JSON.parse(fs.readFileSync(side, "utf8"));
      meta.handed_over = new Date().toISOString();
      fs.writeFileSync(side, JSON.stringify(meta, null, 1));
    } catch {
      /* no sidecar: nothing to mark */
    }
  }

  /** Recordings saved but never handed over (the app closed or crashed first). */
  async handOverLeftovers(): Promise<void> {
    if (!this.metaDir || !fs.existsSync(this.metaDir)) return;
    for (const f of fs.readdirSync(this.metaDir).filter((n) => n.endsWith(".json")).sort()) {
      try {
        const meta = JSON.parse(fs.readFileSync(path.join(this.metaDir, f), "utf8"));
        const video: string = meta.video || "";
        if (!meta.handed_over && !meta.error && fs.existsSync(video)) {
          this.log(`recorder: handing over ${path.basename(video)} (not handed over before)`);
          await this.handOver(video);
        }
      } catch {
        /* a broken sidecar: skip it */
      }
    }
  }

  /** A recording's notes file: <data>/recordings/<its name>.json (not beside the video: the app
   * renames recordings after their scan). */
  private metaFile(video: string): string {
    return path.join(this.metaDir, path.basename(video).replace(/\.[^.]+$/, "") + ".json");
  }

  private async inputDevice(name: string): Promise<{ id: string; name: string } | null> {
    try {
      const info = await this.rec.queryInformation();
      return (info?.audio?.inputDevices || []).find((d: any) => d.name === name) || null;
    } catch {
      return null;
    }
  }

  get busy(): boolean {
    return this.state !== "idle";
  }

  /** Stop and wait for the file to be finished (app quit). */
  async finish(timeoutMs = 30_000): Promise<void> {
    await this.stop("app quit");
    const end = Date.now() + timeoutMs;
    while (this.busy && Date.now() < end) await new Promise((r) => setTimeout(r, 200));
  }
}
