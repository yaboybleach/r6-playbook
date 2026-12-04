/**
 * Parity with the Python app (the oracle): the same real game event logs must give the same match
 * records. Runs only with R6PB_PARITY=1 (it reads the player's own logs).
 */
import { execFileSync } from "child_process";
import * as fs from "fs";
import * as path from "path";
import { describe, expect, it } from "vitest";
import { setDataDir } from "../../src/core/gameData";
import { matches, readLog, recordingsOf, toRecord } from "../../src/core/gepMatch";

const REPO = path.resolve(__dirname, "../../..");
const LOGS = path.join(process.env.LOCALAPPDATA || "", "R6 Playbook", "gep");

/** Equal, with numbers compared to 1e-6 (Python and JS round floats the same, but stay safe). */
export function same(a: any, b: any, at = "$"): string | null {
  if (typeof a === "number" && typeof b === "number") return Math.abs(a - b) < 1e-6 ? null : `${at}: ${a} != ${b}`;
  if (a === null || b === null || typeof a !== "object" || typeof b !== "object") return a === b ? null : `${at}: ${JSON.stringify(a)} != ${JSON.stringify(b)}`;
  if (Array.isArray(a) !== Array.isArray(b)) return `${at}: array vs object`;
  const keys = new Set([...Object.keys(a), ...Object.keys(b)]);
  for (const k of keys) {
    const d = same(a[k], b[k], `${at}.${k}`);
    if (d) return d;
  }
  return null;
}

describe.runIf(process.env.R6PB_PARITY === "1")("game event match records: TypeScript = Python", () => {
  it("every logged match", () => {
    setDataDir(path.join(REPO, "r6playbook", "data"));
    const py = JSON.parse(execFileSync(path.join(REPO, ".venv", "Scripts", "python.exe"), [path.join(__dirname, "dump_gep.py"), REPO], { encoding: "utf8", maxBuffer: 200e6 }));
    const data = path.dirname(LOGS);
    let n = 0;
    for (const f of fs.readdirSync(LOGS).filter((x) => x.endsWith(".jsonl")).sort()) {
      const recs = readLog(path.join(LOGS, f));
      const ts = matches(recs).filter((m) => m.rounds.length).map((m) => toRecord(m, path.join(LOGS, f), recordingsOf(recs, data), null));
      // the log path is written the way each side builds it
      for (const r of [...ts, ...py[f]]) r.game_events = path.basename(r.game_events || "");
      expect(same(ts, py[f]), f).toBeNull();
      n += ts.length;
    }
    expect(n).toBeGreaterThan(0);
  });
});
