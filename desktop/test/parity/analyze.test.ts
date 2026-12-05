/** Parity with the Python app: writing a scored match (CSVs, meta, report). R6PB_PARITY=1 only. */
import { execFile } from "child_process";
import * as fs from "fs";
import * as os from "os";
import * as path from "path";
import { promisify } from "util";
import { describe, expect, it } from "vitest";
import { data } from "../../src/api/paths";
import { links } from "../../src/api/routes/matches";
import { readCsv } from "../../src/core/csv";
import { setDataDir } from "../../src/core/gameData";
import * as history from "../../src/core/history";
import { pyFloat } from "../../src/core/py";
import { stored } from "../../src/core/replays";
import { availableMaps } from "../../src/scan/callouts";
import { analyzeRows } from "../../src/scan/analyze";
import { loadFrames } from "../../src/scan/frames";
import { same } from "./same";

const REPO = path.resolve(__dirname, "../../..");
const SUFFIXES = ["_frames.csv", "_events.csv", "_fights.csv", "_plays.csv", "_items.csv", "_plans.csv", "_said.csv", "_rounds.csv"];
/** A CSV's rows with every number-like cell as a number (Python writes 12.0, JS 12). */
const parsed = (f: string) => readCsv(f).map((r) => Object.fromEntries(Object.entries(r).map(([k, v]) => [k, v !== null && v !== "" && pyFloat(v) !== null && !/^\s|\s$/.test(v) ? pyFloat(v) : v])));
const header = (f: string) => fs.readFileSync(f, "utf8").split("\r\n")[0];

describe.runIf(process.env.R6PB_PARITY === "1")("writing a scored match: TypeScript = Python", () => {
  it("CSVs, meta and the report page", async () => {
    setDataDir(path.join(REPO, "r6playbook", "data"));
    const rows = history.matches(data("history.db"));
    const [linked] = links(rows, stored(data("replays")));
    const pick = [...rows.filter((m) => linked.has(m.id)).slice(0, 4), ...rows.filter((m) => !linked.has(m.id)).slice(0, 2)].map((m) => m.id);
    const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "r6pb-analyze-"));
    const { stdout } = await promisify(execFile)(path.join(REPO, ".venv", "Scripts", "python.exe"), [path.join(__dirname, "dump_analyze.py"), REPO, path.join(tmp, "py"), ...pick.map(String)], { encoding: "utf8", maxBuffer: 1e8 });
    const done: Record<string, string> = JSON.parse(stdout);
    const d: string[] = [];
    for (const [id, pyPrefix] of Object.entries(done)) {
      const m = rows.find((x) => x.id === Number(id))!;
      const dir = path.join(tmp, "ts", id);
      fs.mkdirSync(dir, { recursive: true });
      const name = path.basename(m.prefix), prefix = path.join(dir, name);
      for (const s of ["_frames.csv", "_meta.json"]) if (fs.existsSync(m.prefix + s)) fs.copyFileSync(m.prefix + s, prefix + s);
      const meta = JSON.parse(fs.readFileSync(prefix + "_meta.json", "utf8"));
      analyzeRows(loadFrames(prefix + "_frames.csv"), prefix, { map: availableMaps().includes(meta.map) ? meta.map : null, replay: linked.get(Number(id)) ?? null });
      for (const s of SUFFIXES) {
        if (s === "_frames.csv") {
          // (the frame rows' own key order differs; the values are what the readers use)
          d.push(same(parsed(prefix + s), parsed(pyPrefix + s), `${id}${s}`) || "");
          continue;
        }
        if (header(prefix + s) !== header(pyPrefix + s)) d.push(`${id}${s}: header ${header(prefix + s)} != ${header(pyPrefix + s)}`);
        d.push(same(parsed(prefix + s), parsed(pyPrefix + s), `${id}${s}`) || "");
      }
      d.push(same(JSON.parse(fs.readFileSync(prefix + "_meta.json", "utf8")), JSON.parse(fs.readFileSync(pyPrefix + "_meta.json", "utf8")), `${id}_meta`) || "");
      const a = fs.readFileSync(prefix + "_report.html", "utf8"), b = fs.readFileSync(pyPrefix + "_report.html", "utf8");
      if (a !== b) {
        let i = 0;
        while (i < a.length && a[i] === b[i]) i++;
        d.push(`${id} report differs at ${i}: ...${a.slice(Math.max(0, i - 80), i + 80)}... vs ...${b.slice(Math.max(0, i - 80), i + 80)}...`);
      }
    }
    console.log("matches written", Object.keys(done).length);
    expect(d.filter(Boolean)).toEqual([]);
  }, 600_000);
});
