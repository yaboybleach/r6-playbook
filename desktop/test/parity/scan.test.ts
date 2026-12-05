/** Parity with the Python app: scoring every saved scan from its frames. R6PB_PARITY=1 only. */
import { execFile } from "child_process";
import { promisify } from "util";
import * as path from "path";
import { describe, expect, it } from "vitest";
import { data } from "../../src/api/paths";
import { links } from "../../src/api/routes/matches";
import { setDataDir } from "../../src/core/gameData";
import * as history from "../../src/core/history";
import { stored } from "../../src/core/replays";
import { loadFrames } from "../../src/scan/frames";
import { computeMatch } from "../../src/scan/pipeline";
import { same } from "./same";

const REPO = path.resolve(__dirname, "../../..");
const ROW_KEYS = ["video_s", "round", "phase", "side", "callout", "room_stable", "clock_est", "enemies_stable", "enemies_alive", "team_alive", "health_stable", "ammo_1_stable", "secondary_stable", "secondary_row"];
const plain = (x: any) => JSON.parse(JSON.stringify(x));
const obj = (m: Map<any, any>, f = (v: any) => v) => Object.fromEntries([...m].map(([k, v]) => [String(k), f(v)]));

describe.runIf(process.env.R6PB_PARITY === "1")("scoring saved scans: TypeScript = Python", () => {
  it("every scan", async () => {
    setDataDir(path.join(REPO, "r6playbook", "data"));
    const only = (process.env.R6PB_ONLY || "").split(",").filter(Boolean);
    const t0 = Date.now();
    const { stdout } = await promisify(execFile)(path.join(REPO, ".venv", "Scripts", "python.exe"), [path.join(__dirname, "dump_scan.py"), REPO, ...only], { encoding: "utf8", maxBuffer: 2e9 });
    const tPy = Date.now() - t0;
    const lines = stdout.split("\n").filter(Boolean);
    let tTs = 0;
    const rows = history.matches(data("history.db"));
    const [linked] = links(rows, stored(data("replays")));
    const diffs: string[] = [];
    let n = 0, events = 0, fights = 0, scored = 0, fixes = 0;
    for (const line of lines) {
      const py = JSON.parse(line);
      const rep = linked.get(py.id);
      const t1 = Date.now();
      const r = computeMatch(loadFrames(py.prefix + "_frames.csv"), py.map, null, null, rep?.intel ?? null);
      tTs += Date.now() - t1;
      const ts: any = { map_name: r.map_name, events: r.events, fights: r.fights, plays: r.plays, items: r.items, rounds: r.rounds, totals: r.totals, replay_fixes: r.replay_fixes };
      ts.enemies = obj(r.enemies);
      ts.sites = obj(r.sites);
      ts.lineups = obj(r.lineups);
      ts.loadouts = obj(r.loadouts, (lo) => [lo.operator, lo.gadget]);
      ts.rows = r.rows.map((x: any) => Object.fromEntries(ROW_KEYS.map((k) => [k, x[k] ?? null])));
      const d = same(plain(ts), py.out, `[${py.id} ${path.basename(py.prefix)}]`);
      if (d) diffs.push(d);
      n++;
      events += r.events.length;
      fights += r.fights.length;
      scored += r.plays.filter((p: any) => p.score != null).length;
      fixes += r.replay_fixes.length;
      await new Promise((res) => setImmediate(res));
    }
    console.log("scans compared", n, "differing", diffs.length, "events", events, "fights", fights, "scored plays", scored, "report fixes", fixes, "| python s", tPy / 1000, "typescript s", tTs / 1000);
    expect(diffs.slice(0, 12)).toEqual([]);
  }, 1_800_000);
});
