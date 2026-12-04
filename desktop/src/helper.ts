/**
 * The Python helper: today's R6 Playbook service, run headless (`app --headless`).
 *
 * It serves the page and the API on 127.0.0.1:<port>. We make the token (R6PLAYBOOK_TOKEN), so we
 * can call the API too. The link (r6playbook/app/shell.py):
 *   POST /api/shell/events  a long poll: what the helper wants (show, caller, notify, quit)
 *   POST /api/shell/quit    we're closing: it finishes any recording, then exits
 * It also quits by itself if this process disappears (--parent-pid).
 */
import { ChildProcess, spawn } from "child_process";
import { randomBytes } from "crypto";
import { EventEmitter } from "events";
import * as fs from "fs";
import * as path from "path";

export const ALREADY_RUNNING = 3; // the helper's exit code when another R6 Playbook has the app

export interface ShellEvent {
  kind: "show" | "caller" | "notify" | "quit" | "record" | string;
  title?: string;
  text?: string;
  what?: string; // record: "start", "end" or "toggle"
}

export interface HelperOptions {
  packaged: boolean;
  resourcesPath: string;
  repoRoot: string; // dev only: the folder with r6playbook/
  port: number;
  extraArgs?: string[];
  log: (line: string) => void;
}

function command(o: HelperOptions, args: string[]): { file: string; args: string[]; cwd: string } {
  const exe = process.env.R6PB_HELPER_EXE;
  if (o.packaged || exe) {
    // the frozen helper ("R6 Playbook.exe", tools/build.py): its arguments go to `app`
    const file = exe ? path.resolve(o.repoRoot, "desktop", exe) : path.join(o.resourcesPath, "helper", "R6 Playbook.exe");
    return { file, args, cwd: path.dirname(file) };
  }
  const py = process.env.R6PB_PYTHON
    ? path.resolve(o.repoRoot, "desktop", process.env.R6PB_PYTHON)
    : path.join(o.repoRoot, ".venv", "Scripts", "python.exe");
  return { file: py, args: ["-m", "r6playbook.cli", "app", ...args], cwd: o.repoRoot };
}

export class Helper extends EventEmitter {
  readonly token = randomBytes(24).toString("base64url");
  readonly base: string;
  private proc: ChildProcess | null = null;
  private exited = false;
  private polling = false;

  constructor(private o: HelperOptions) {
    super();
    this.base = `http://127.0.0.1:${o.port}`;
  }

  get pageUrl(): string {
    return `http://localhost:${this.o.port}/`;
  }

  get running(): boolean {
    return this.proc !== null && !this.exited;
  }

  start(): void {
    const c = command(this.o, [
      "--headless", "--port", String(this.o.port), "--parent-pid", String(process.pid), ...(this.o.extraArgs ?? []),
    ]);
    if (!fs.existsSync(c.file)) {
      throw new Error(`the helper isn't there: ${c.file}`);
    }
    this.o.log(`starting the helper: ${c.file} ${c.args.join(" ")}`);
    const p = spawn(c.file, c.args, {
      cwd: c.cwd,
      env: { ...process.env, R6PLAYBOOK_TOKEN: this.token, PYTHONUNBUFFERED: "1", PYTHONIOENCODING: "utf-8" },
      stdio: ["ignore", "pipe", "pipe"],
      windowsHide: true,
    });
    this.proc = p;
    const line = (prefix: string) => (buf: Buffer) => {
      for (const l of buf.toString("utf8").split(/\r?\n/)) if (l.trim()) this.o.log(`${prefix}${l}`);
    };
    p.stdout?.on("data", line("helper: "));
    p.stderr?.on("data", line("helper! "));
    p.on("error", (e) => {
      this.o.log(`helper didn't start: ${e.message}`);
      this.exited = true;
      this.emit("exit", -1);
    });
    p.on("exit", (code) => {
      this.exited = true;
      this.o.log(`helper exited (${code})`);
      this.emit("exit", code ?? -1);
    });
  }

  /** Resolves once the API answers; rejects if the helper exits first or `timeoutMs` passes. */
  async ready(timeoutMs = 90_000): Promise<void> {
    const end = Date.now() + timeoutMs;
    while (Date.now() < end) {
      if (this.exited) throw new Error("the helper exited while starting");
      try {
        const r = await fetch(`${this.base}/api/status`, { signal: AbortSignal.timeout(2000) });
        if (r.ok) return;
      } catch {
        /* not up yet */
      }
      await new Promise((res) => setTimeout(res, 300));
    }
    throw new Error("the helper didn't answer in time");
  }

  private async post(p: string, body: unknown, timeoutMs: number): Promise<any> {
    const r = await fetch(`${this.base}${p}`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-R6PLAYBOOK-Token": this.token },
      body: JSON.stringify(body),
      signal: AbortSignal.timeout(timeoutMs),
    });
    if (!r.ok) throw new Error(`${p}: HTTP ${r.status}`);
    return r.json();
  }

  /** Emits "event" for everything the helper asks of the window side, until it exits. */
  pollEvents(): void {
    if (this.polling) return;
    this.polling = true;
    const loop = async () => {
      while (this.running) {
        try {
          const { events } = await this.post("/api/shell/events", { wait: 25 }, 35_000);
          for (const e of events as ShellEvent[]) this.emit("event", e);
        } catch {
          if (this.running) await new Promise((res) => setTimeout(res, 1000));
        }
      }
    };
    void loop();
  }

  /** The player's recorder settings (recordings folder, fps, mic, monitor), from the helper. */
  async recorderSettings(): Promise<{ folder: string; fps: number; mic: string | null; monitor: number | null; overlay?: boolean } | null> {
    try {
      const r = await fetch(`${this.base}/api/shell/recorder`, { signal: AbortSignal.timeout(3000) });
      return r.ok ? ((await r.json()) as any) : null;
    } catch {
      return null;
    }
  }

  /** The folder the player picked in the shell's dialog (the page asked for it: pickfolder). */
  async pickedFolder(id: string, folder: string | null): Promise<void> {
    try {
      await this.post("/api/shell/picked", { id, path: folder }, 5000);
    } catch {
      /* the page stops waiting by itself */
    }
  }

  /** The shell's recorder state, for the page (POST /api/shell/recorder). */
  async recorderState(state: object): Promise<void> {
    if (!this.running) return;
    try {
      await this.post("/api/shell/recorder", state, 5000);
    } catch {
      /* the next change reports again */
    }
  }

  /** A match recording the shell saved: the helper scans it and reads its game events. */
  async recordingSaved(video: string): Promise<boolean> {
    if (!this.running) return false;
    try {
      const r = await this.post("/api/recording/new", { video }, 15_000);
      this.o.log(`helper: took ${path.basename(video)}${r?.queued ? " (scan queued)" : ""}`);
      return true;
    } catch (e) {
      this.o.log(`couldn't hand ${path.basename(video)} to the helper: ${(e as Error).message}`);
      return false;
    }
  }

  /** Ask the helper to quit (it finishes a recording first); kill it if it takes too long. */
  async quit(graceMs = 150_000): Promise<void> {
    if (!this.running) return;
    const gone = new Promise<void>((res) => this.once("exit", () => res()));
    let grace = graceMs;
    try {
      await this.post("/api/shell/quit", {}, 5000);
    } catch (e) {
      // it may be quitting already (its answer lost as it closed): give it a moment, not a kill
      this.o.log(`couldn't ask the helper to quit (${(e as Error).message})`);
      grace = Math.min(graceMs, 15_000);
    }
    const timer = setTimeout(() => {
      this.o.log("the helper didn't finish in time: stopping it");
      this.kill();
    }, grace);
    await gone;
    clearTimeout(timer);
  }

  kill(): void {
    if (this.proc && !this.exited) this.proc.kill();
  }
}
