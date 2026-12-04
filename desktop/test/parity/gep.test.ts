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
import { same } from "./same";

const REPO = path.resolve(__dirname, "../../..");
const LOGS = path.join(process.env.LOCALAPPDATA || "", "R6 Playbook", "gep");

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
