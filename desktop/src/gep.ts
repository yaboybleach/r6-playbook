/**
 * Siege's game events (Overwolf GEP), phase 2 of docs/plan_ow_electron.md: logged, not used yet.
 *
 * From Siege starting to Siege closing, every event and info update goes to one JSON-lines file,
 * <data>/gep/<start time>.jsonl:
 *   {"t": "<ISO time>", "ms": <ms since the log began>, "type": "event" | "info" | "state" | "note",
 *    "feature": ..., "key": ..., "category": ..., "value": ...}
 * "state" lines are getInfo() snapshots (at the start, and when asked). The log is the raw material
 * for phase 4 (match pages built from events). It holds other players' in-game names, so it stays
 * on this PC like the rest of the data folder, and only the newest KEEP logs are kept.
 */
import { EventEmitter } from "events";
import * as fs from "fs";
import * as path from "path";

export const SIEGE = 10826; // kGepSupportedGameIds.Rainbow6Siege
const KEEP = 40;
// Siege's features in Overwolf's docs (live-game-data-gep, Rainbow Six Siege): the fallback.
const DOCUMENTED = ["game_info", "match", "match_info", "roster", "kill", "death", "me", "defuser", "damage"];

type Log = (line: string) => void;

/**
 * Also tells the rest of the shell what happens, as events:
 *   "phase" (phase)          game_info/phase: lobby, loading, announce, ..., round_results
 *   "map" (map_id)           match_info/map_id, Siege's own name ("KAFE DOSTOYEVSKY")
 *   "role" (attack|defense)  your side, from your roster line
 *   "match-start"            match_info/match_start
 *   "match-end"              match_info/match_end
 *   "exit"                   Siege closed
 */
export class GameEventLog extends EventEmitter {
  private gep: any = null;
  private file: string | null = null;
  private started = 0;
  private lines = 0;

  constructor(private dir: string, private log: Log) {
    super();
  }

  get current(): string | null {
    return this.file;
  }

  /** Called when the gep package is ready (app.overwolf.packages.gep). */
  attach(gep: any): void {
    if (this.gep) return;
    this.gep = gep;
    gep.on("game-detected", (e: { enable: () => void }, gameId: number, name: string) => {
      if (gameId !== SIEGE) return;
      this.log(`game events: ${name} detected; enabling`);
      e.enable();
      void this.begin();
    });
    gep.on("game-exit", (_e: unknown, gameId: number) => {
      if (gameId !== SIEGE) return;
      this.note("game-exit");
      this.end();
      this.emit("exit");
    });
    gep.on("elevated-privileges-required", (_e: unknown, gameId: number) => {
      if (gameId !== SIEGE) return;
      this.log("game events: Siege runs as administrator, so its events can't be read. Start Siege normally.");
      this.note("elevated-privileges-required");
    });
    gep.on("new-game-event", (_e: unknown, gameId: number, d: any) => {
      if (gameId !== SIEGE) return;
      this.write({ type: "event", feature: d?.feature, key: d?.key, value: d?.value });
      if (d?.key === "match_start") this.emit("match-start");
      else if (d?.key === "match_end") this.emit("match-end");
    });
    gep.on("new-info-update", (_e: unknown, gameId: number, d: any) => {
      if (gameId !== SIEGE) return;
      this.write({ type: "info", feature: d?.feature, category: d?.category, key: d?.key, value: d?.value });
      if (d?.key === "phase" && typeof d.value === "string") this.emit("phase", d.value);
      else if (d?.key === "map_id" && typeof d.value === "string" && d.value) this.emit("map", d.value);
      else if (d?.key === "match_id" && d.value) this.emit("match-id", String(d.value)); // the saved record's id too (gepMatch)
      else if (d?.feature === "match" && d?.key === "number" && Number(d.value) > 0) this.emit("round", Number(d.value)); // at "announce", before the round's ban phase
      else if (d?.key === "game_mode" && d.value) {
        try {
          const g = typeof d.value === "string" ? JSON.parse(d.value) : d.value;
          if (g?.playlist) this.emit("mode", String(g.playlist)); // RANKED, UNRANKED, QUICK MATCH, ...
        } catch {
          /* not JSON */
        }
      }
      else if (typeof d?.key === "string" && d.key.startsWith("roster_") && typeof d.value === "string" && d.value.includes('"is_local":true')) {
        try {
          const role = JSON.parse(d.value).role; // your side this round: attacker / defender
          if (role) this.emit("role", role === "defender" ? "defense" : "attack");
        } catch {
          /* a half roster line: the next one comes soon */
        }
      }
    });
    gep.on("error", (_e: unknown, gameId: number, error: string) => {
      this.log(`game events error (${gameId}): ${error}`);
      if (gameId === SIEGE) this.note("error", error);
    });
    this.log("game events: listening for Siege");
  }

  private async begin(): Promise<void> {
    this.end();
    fs.mkdirSync(this.dir, { recursive: true });
    const stamp = new Date().toISOString().replace(/[:.]/g, "-").replace("T", "_").slice(0, 19);
    this.file = path.join(this.dir, `${stamp}.jsonl`);
    this.started = Date.now();
    this.lines = 0;
    this.prune();
    this.log(`game events: logging to ${this.file}`);
    // Every feature Siege offers: this log is for finding out what comes, and when.
    // getFeatures may give an empty list (it did in every test, while info flowed anyway): ask for
    // ~20 s, then fall back to the features Overwolf documents for Siege.
    const file = this.file;
    let features: string[] = [];
    for (let i = 0; i < 7 && this.file === file; i++) {
      try {
        features = ((await this.gep.getFeatures(SIEGE)) as string[] | undefined) ?? [];
      } catch (e) {
        this.note("features-error", String((e as Error)?.message ?? e));
      }
      if (features.length) break;
      await new Promise((res) => setTimeout(res, 3000));
    }
    if (this.file !== file) return; // Siege closed meanwhile
    if (!features.length) {
      features = DOCUMENTED;
      this.log("game events: Siege listed no features; using the documented ones");
    }
    for (let i = 0; i < 10; i++) {
      try {
        await this.gep.setRequiredFeatures(SIEGE, features);
        this.note("features", features);
        this.log(`game events: features on: ${features.join(", ")}`);
        break;
      } catch (e) {
        if (i === 9) {
          this.log(`game events: couldn't set the features: ${(e as Error)?.message ?? e}`);
          this.note("features-failed", String((e as Error)?.message ?? e));
        }
        await new Promise((res) => setTimeout(res, 3000));
      }
    }
    await this.snapshot("start");
  }

  /** The game's current info, as one "state" line. */
  async snapshot(why: string): Promise<void> {
    if (!this.gep || !this.file) return;
    try {
      this.write({ type: "state", key: why, value: await this.gep.getInfo(SIEGE) });
    } catch (e) {
      this.note("state-failed", String((e as Error)?.message ?? e));
    }
  }

  private end(): void {
    if (this.file) this.log(`game events: log closed (${this.lines} lines)`);
    this.file = null;
  }

  /** A line from elsewhere in the shell (the recorder's start and stop), on the same clock. */
  note(key: string, value?: unknown): void {
    this.write({ type: "note", key, value });
  }

  private write(rec: Record<string, unknown>): void {
    if (!this.file) return;
    const line = JSON.stringify({ t: new Date().toISOString(), ms: Date.now() - this.started, ...rec });
    try {
      fs.appendFileSync(this.file, line + "\n", "utf8");
      this.lines++;
    } catch (e) {
      this.log(`game events: couldn't write the log: ${(e as Error).message}`);
    }
  }

  private prune(): void {
    try {
      const logs = fs
        .readdirSync(this.dir)
        .filter((f) => f.endsWith(".jsonl"))
        .sort();
      for (const f of logs.slice(0, Math.max(0, logs.length - KEEP))) fs.unlinkSync(path.join(this.dir, f));
    } catch {
      /* best effort */
    }
  }
}
